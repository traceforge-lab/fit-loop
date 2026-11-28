"""Rebuild the README figure from examples/fitloop-ledger.json: python docs/make_charts.py"""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "fusion" / "FitLoop"), str(ROOT / "docs")]
import fit_loop  # noqa: E402
import svgchart  # noqa: E402

ledger = json.loads((ROOT / "examples/fitloop-ledger.json").read_text())
STYLE = {"tight": ("bad", "tight"), "good": ("good", "good"), "loose": ("warn", "loose"), None: ("muted", "not printed")}
rows, marks = [], []
for index, run in enumerate(ledger["runs"]):
    label = f"{run.get('material')} · {run.get('orientation')} (run {run['id']})"
    rows.append((label, [(s["value"], *STYLE[s["result"]]) for s in run["samples"]]))
    advice = fit_loop.recommend(ledger, material=run.get("material"))
    if "value" in advice:
        marks.append((index, advice["value"], f"apply {advice['value']} mm ({advice['status']})"))

svgchart.strip(
    ROOT / "docs/fit-samples.svg",
    "Printed clearance samples and the value FitLoop applies",
    "Three small samples per material instead of full reprints of the lid. Results stay with their print conditions.",
    rows, (0.05, 0.40), " mm", marks,
    note="PLA had no sample that fit, so FitLoop interpolates between tight and loose and asks for one confirmation print.",
)
print("wrote docs/fit-samples.svg")
