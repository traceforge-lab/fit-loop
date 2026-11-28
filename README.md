# FitLoop

A sliding lid can take several full prints before the clearance is right for one printer and one material. FitLoop prints only the contact zone instead. A Fusion add-in exports one small 3MF per clearance value, each named after its value. You print them, say which one fits, and the add-in writes that value back to the model's clearance parameter after you confirm. Every run is recorded with printer, material, nozzle, layer height, and orientation, so the next part made under the same conditions starts from a tested value.

The project has two parts that share one ledger file:

- `fusion/FitLoop`: the Fusion add-in (Windows and macOS) with *Export fit samples* and *Apply fit*.
- `fit-loop`: a dependency-free command line tool, used by the Claude Code plugin, that plans runs, records results, and recommends a value. It also works with any CAD tool that exports from a parameter.

## Results on the example

![Clearance samples on a shared axis: PETG fits at 0.20 mm; PLA is tight at 0.15 and loose at 0.25, so FitLoop interpolates 0.20 and asks for one confirmation print](docs/fit-samples.svg)

Each run prints three small samples of the contact zone instead of the whole lid. FitLoop keeps the results with the printer, material, and orientation they came from, so PLA and PETG never share a value by accident.

| Run | Samples (mm) | Recommendation |
| --- | --- | --- |
| r1 · PETG · flat | 0.10 tight · 0.20 good · 0.30 loose | 0.20 mm, tested |
| r2 · PLA · flat | 0.15 tight · 0.25 loose · 0.35 not printed | 0.20 mm, interpolated: print once to confirm |

## How it works

```mermaid
flowchart LR
    P[User parameter<br/>lid_clearance] --> X[Export fit samples<br/>set value → export 3MF → next]
    X --> R[Restore the original value]
    X --> L[(fitloop-ledger.json<br/>values, files, conditions)]
    L --> Pr[Print the samples]
    Pr --> M[Mark tight / good / loose<br/>in Fusion or with fit-loop record]
    M --> Rec[recommend:<br/>median of good, or midpoint]
    Rec --> Q{Confirm in Fusion?}
    Q -- yes --> A[Write value to the parameter<br/>record it in the ledger]
```

## Install

The add-in: copy or link `fusion/FitLoop` into the Fusion add-ins folder (`%appdata%\Autodesk\Autodesk Fusion 360\API\AddIns` on Windows, `~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns` on macOS), then start it from **Utilities › Add-ins › Scripts and Add-ins**. The two commands appear under **Utilities › Add-ins**.

The command and the Claude Code plugin:

```sh
git clone https://github.com/traceforge-lab/fit-loop.git
cd fit-loop
python -m pip install .
```

```text
/plugin marketplace add traceforge-lab/fit-loop
/plugin install fit-loop@traceforge-fit-loop
/reload-plugins
```

## Workflow

1. In Fusion, drive the fit from a user parameter, for example `lid_clearance = 0.15 mm`, used by the lid and rail sketches.
2. Model a test body that holds only the contact zone, such as a 15 mm slice of the lid and rail that follows the same parameter.
3. Run **FitLoop: Export fit samples**. Pick the parameter and the test body, enter the values (`0.10, 0.20, 0.30`) and the print conditions, and choose a folder. FitLoop sets each value, exports `lid-lid_clearance-0.20mm.3mf` and the rest, restores the original value, and writes `fitloop-ledger.json` in that folder.
4. Print the samples together, in the orientation you recorded.
5. Run **FitLoop: Apply fit**, open the ledger, and mark each sample `tight`, `good`, or `loose`. FitLoop recommends a value and asks before it changes the parameter. The change is a single undo step and is recorded in the ledger.

Or ask Claude: `/fit-loop:fit path/to/fitloop-ledger.json`.

## Command line

```sh
fit-loop plan LEDGER --part NAME --parameter NAME (--values "0.1,0.2,0.3" | --start 0.1 --step 0.1 --count 3) [--original 0.15] [--printer ...] [--material ...] [--nozzle ...] [--layer-height ...] [--orientation ...]
fit-loop record LEDGER --value 0.2 --result good [--run r2] [--note TEXT]
fit-loop recommend LEDGER [--printer ...] [--material ...] [--orientation ...]
fit-loop show LEDGER
```

`recommend` uses only runs that match the conditions you pass:

| Status | Meaning |
| --- | --- |
| `tested` | At least one sample fit; the value is the median of the good ones. |
| `interpolated` | Halfway between the loosest tight and the tightest loose sample. Print it once before applying. |
| `all_tight`, `all_loose` | No value yet; `next_series` lists three values to print next. |
| `inconsistent`, `no_results` | Overlapping results or nothing recorded. |

`recommend` returns 0 with a value, 1 without one, and 2 when the ledger cannot be read.

```sh
fit-loop recommend examples/fitloop-ledger.json --material PETG   # tested: 0.2
fit-loop recommend examples/fitloop-ledger.json --material PLA    # interpolated: 0.2, print a confirmation sample
```

## Status

The core and its command line are tested in CI. The add-in is tested against a stand-in for the Fusion API that checks the export loop sets each value, exports, restores the original expression, and writes the ledger; it has not yet been run in this repository's CI against Fusion itself, so please report any API differences you meet. A later version will expose the same actions to Claude through MCP.

## Contribute

`python docs/make_charts.py` reruns the example and rebuilds the figure in `docs/`. Run `python -m unittest discover -s tests -v`. Use `claude plugin validate .` to check the marketplace metadata.

MIT licensed.
