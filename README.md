<!-- traceforge:header:start -->
<p align="center"><img src=".github/assets/banner.svg" alt="FitLoop: Closes the loop between a printed fit test and the editable clearance parameter in your Fusion 360 model." width="100%"></p>

<p align="center">
  <a href="https://github.com/traceforge-lab/fit-loop/actions/workflows/ci.yml"><img src="https://github.com/traceforge-lab/fit-loop/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+">
  <a href="#install"><img src="https://img.shields.io/badge/Claude%20Code-plugin-D97757?logo=claude&logoColor=white" alt="Claude Code plugin"></a>
</p>

<p align="center"><a href="#how-it-works">How it works</a> · <a href="#install">Install</a> · <a href="#workflow">Workflow</a> · <a href="#command-line">Command line</a> · <a href="#status">Status</a> · <a href="#support">Support</a></p>
<!-- traceforge:header:end -->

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

<!-- traceforge:footer:start -->

## Project layout

| Path | Contents |
| --- | --- |
| [`.claude-plugin/`](.claude-plugin) | Claude Code marketplace manifest |
| [`.github/`](.github) | CI workflows, issue and pull request templates |
| [`docs/`](docs) | Guides, README figures and the script that rebuilds them |
| [`examples/`](examples) | Runnable examples and fixtures used in this README |
| [`fusion/`](fusion) | Fusion 360 add-in |
| [`plugins/fit-loop/`](plugins/fit-loop) | Claude Code plugin: manifest, skills, and its README |
| [`tests/`](tests) | Test suite |
| [`pyproject.toml`](pyproject.toml) | Python package metadata |

## Support

Questions, bugs and ideas are welcome in English or Portuguese.

- 🐞 [Report a bug or request a feature](https://github.com/traceforge-lab/fit-loop/issues/new/choose)
- 🤝 [Contributing guide](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md)
- 🔒 [Security policy](SECURITY.md). Report vulnerabilities privately; never in a public issue.

## More from TraceForge Lab

| Project | What it does |
| --- | --- |
| [**BenchReceipt**](https://github.com/traceforge-lab/bench-receipt) | Ties a bench test on real hardware to the firmware revision, board and configuration, with a timestamped serial log. |
| [**ProofGate**](https://github.com/traceforge-lab/proof-gate) | Stops Claude Code from claiming tests pass or a bug is fixed unless a check ran after the last edit and succeeded. |
| [**VerifyStamp**](https://github.com/traceforge-lab/verify-stamp) | Shows which verification results still apply to the code in your Git worktree, and marks the rest stale. |
| [**SourceLedger**](https://github.com/traceforge-lab/source-ledger) | Keeps each claim tied to its source file, page and excerpt, and lists the claims to review when a source changes. |
| [**ThreadRelay**](https://github.com/traceforge-lab/threadrelay) | Recover past project decisions in Claude Code from the conversations you choose, with sources. Local-only. |

→ [All TraceForge Lab projects](https://github.com/traceforge-lab)

## License

Released under the [MIT](LICENSE) license.

---

<p align="center"><sub>Maintained by <a href="https://github.com/traceforge-lab">TraceForge Lab</a> · FitLoop</sub></p>
<!-- traceforge:footer:end -->
