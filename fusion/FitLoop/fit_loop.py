"""FitLoop core: fit-test series, the print ledger, and clearance recommendations.

This module has no dependencies. The Fusion 360 add-in imports it from the same folder,
and the `fit-loop` command uses it from the terminal and from Claude Code.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import statistics
import sys

RESULTS = ("tight", "good", "loose")
LEDGER_NAME = "fitloop-ledger.json"


class FitLoopError(Exception):
    """The ledger or the request could not be used."""


def series(start, step, count):
    if count < 1 or count > 12:
        raise FitLoopError("count must be between 1 and 12")
    if step <= 0:
        raise FitLoopError("step must be positive")
    return [round(start + step * index, 4) for index in range(count)]


def parse_values(text):
    try:
        values = sorted({round(float(item), 4) for item in re.split(r"[,;\s]+", text.strip()) if item})
    except ValueError as error:
        raise FitLoopError(f"cannot read values from {text!r}") from error
    if not values or len(values) > 12:
        raise FitLoopError("give between 1 and 12 values")
    return values


def sample_name(part, parameter, value, unit="mm"):
    clean = re.sub(r"[^\w-]+", "_", f"{part}-{parameter}").strip("_")
    return f"{clean}-{value:.2f}{unit}.3mf"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(path):
    path = Path(path)
    if not path.exists():
        raise FitLoopError(f"{path}: ledger not found")
    try:
        ledger = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise FitLoopError(f"{path}: {error}") from error
    if not isinstance(ledger.get("runs"), list):
        raise FitLoopError(f"{path}: expected a 'runs' list")
    return ledger


def save(path, ledger):
    Path(path).write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def new_ledger(part, parameter, unit="mm"):
    return {"version": 1, "part": part, "parameter": parameter, "unit": unit, "runs": [], "applied": []}


def add_run(ledger, values, original, conditions, files=None):
    """Record a set of exported samples. `conditions` holds printer, material, orientation, etc."""
    run_id = f"r{len(ledger['runs']) + 1}"
    files = files or [sample_name(ledger["part"], ledger["parameter"], value, ledger["unit"]) for value in values]
    run = {
        "id": run_id,
        "created": now(),
        "original_value": original,
        **{key: value for key, value in conditions.items() if value not in (None, "")},
        "samples": [{"value": value, "file": file, "result": None} for value, file in zip(values, files)],
    }
    ledger["runs"].append(run)
    return run


def find_run(ledger, run_id=None):
    if not ledger["runs"]:
        raise FitLoopError("the ledger has no runs yet")
    if run_id is None:
        return ledger["runs"][-1]
    for run in ledger["runs"]:
        if run["id"] == run_id:
            return run
    raise FitLoopError(f"no run '{run_id}'")


def record(ledger, value, result, run_id=None, note=None):
    if result not in RESULTS:
        raise FitLoopError(f"result must be one of {', '.join(RESULTS)}")
    run = find_run(ledger, run_id)
    for sample in run["samples"]:
        if abs(sample["value"] - value) < 1e-6:
            sample["result"] = result
            sample["recorded"] = now()
            if note:
                sample["note"] = note
            return run
    raise FitLoopError(f"run {run['id']} has no sample at {value}")


CONDITIONS = ("printer", "material", "nozzle", "layer_height", "orientation")


def recommend(ledger, **filters):
    """Suggest a parameter value from the runs printed under matching conditions."""
    runs = [run for run in ledger["runs"]
            if all(value in (None, "") or str(run.get(key, "")).lower() == str(value).lower()
                   for key, value in filters.items())]
    tested = [sample for run in runs for sample in run["samples"] if sample["result"]]
    unit = ledger.get("unit", "mm")
    base = {"parameter": ledger["parameter"], "unit": unit, "runs": [run["id"] for run in runs],
            "filters": {key: value for key, value in filters.items() if value not in (None, "")}}
    if not tested:
        return {**base, "status": "no_results", "message": "No printed samples have a result yet."}
    good = sorted(sample["value"] for sample in tested if sample["result"] == "good")
    tight = [sample["value"] for sample in tested if sample["result"] == "tight"]
    loose = [sample["value"] for sample in tested if sample["result"] == "loose"]
    conflicts = sorted(set(tight) & set(loose))
    if good:
        value = statistics.median(good)
        message = f"{len(good)} sample(s) fit; using the median of the good values."
        if conflicts:
            message += f" Mixed results at {conflicts} suggest printer variation."
        return {**base, "status": "tested", "value": value, "good": good, "message": message}
    if tight and loose and max(tight) < min(loose):
        value = round((max(tight) + min(loose)) / 2, 4)
        return {**base, "status": "interpolated", "value": value,
                "message": f"Tight at {max(tight)}, loose at {min(loose)}. "
                           f"Print a confirmation sample at {value} before applying."}
    if tight and not loose:
        step = _step(tight)
        nxt = series(max(tight) + step, step, 3)
        return {**base, "status": "all_tight", "next_series": nxt,
                "message": f"Every sample was tight. Print {nxt} next."}
    if loose and not tight:
        step = _step(loose)
        start = max(0.0, min(loose) - 3 * step)
        nxt = [value for value in series(start, step, 3) if value < min(loose)]
        return {**base, "status": "all_loose", "next_series": nxt,
                "message": f"Every sample was loose. Print {nxt} next."}
    return {**base, "status": "inconsistent", "tight": sorted(tight), "loose": sorted(loose),
            "message": "Tight and loose results overlap. Check the printer and reprint the series."}


def _step(values):
    ordered = sorted(set(values))
    gaps = [b - a for a, b in zip(ordered, ordered[1:]) if b > a]
    return round(min(gaps), 4) if gaps else 0.1


def mark_applied(ledger, value, previous, run_id=None):
    entry = {"value": value, "previous": previous, "at": now()}
    if run_id:
        entry["run"] = run_id
    ledger.setdefault("applied", []).append(entry)
    return entry


def utf8_stdout():
    """JSON output keeps non-ASCII text; make sure a Windows console can print it."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower() != "utf-8":
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def main(argv=None):
    utf8_stdout()
    parser = argparse.ArgumentParser(prog="fit-loop", description="Track printed fit tests and recommend a clearance.")
    commands = parser.add_subparsers(dest="command", required=True)

    plan = commands.add_parser("plan", help="start a run in a ledger without Fusion (for any CAD tool)")
    plan.add_argument("ledger")
    plan.add_argument("--part", required=True)
    plan.add_argument("--parameter", required=True)
    plan.add_argument("--values", help="explicit values, e.g. '0.10,0.20,0.30'")
    plan.add_argument("--start", type=float)
    plan.add_argument("--step", type=float, default=0.1)
    plan.add_argument("--count", type=int, default=3)
    plan.add_argument("--original", type=float)
    for key in CONDITIONS:
        plan.add_argument(f"--{key.replace('_', '-')}")

    rec = commands.add_parser("record", help="record how a printed sample fit")
    rec.add_argument("ledger")
    rec.add_argument("--value", type=float, required=True)
    rec.add_argument("--result", choices=RESULTS, required=True)
    rec.add_argument("--run")
    rec.add_argument("--note")

    suggest = commands.add_parser("recommend", help="recommend a value from recorded results")
    suggest.add_argument("ledger")
    for key in CONDITIONS:
        suggest.add_argument(f"--{key.replace('_', '-')}")

    show = commands.add_parser("show", help="print the ledger")
    show.add_argument("ledger")

    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            path = Path(args.ledger)
            ledger = load(path) if path.exists() else new_ledger(args.part, args.parameter)
            if (ledger["part"], ledger["parameter"]) != (args.part, args.parameter):
                raise FitLoopError(f"{path} tracks {ledger['part']}/{ledger['parameter']}")
            if args.values:
                values = parse_values(args.values)
            elif args.start is not None:
                values = series(args.start, args.step, args.count)
            else:
                raise FitLoopError("pass --values or --start")
            conditions = {key: getattr(args, key) for key in CONDITIONS}
            run = add_run(ledger, values, args.original, conditions)
            save(path, ledger)
            result = run
        elif args.command == "record":
            ledger = load(args.ledger)
            result = record(ledger, args.value, args.result, args.run, args.note)
            save(args.ledger, ledger)
        elif args.command == "recommend":
            result = recommend(load(args.ledger), **{key: getattr(args, key) for key in CONDITIONS})
        else:
            result = load(args.ledger)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.command == "recommend" and result["status"] not in ("tested", "interpolated"):
            return 1
        return 0
    except FitLoopError as error:
        print(json.dumps({"status": "error", "error": str(error)}, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
