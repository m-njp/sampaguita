<p align="center">
  <img src="docs/assets/sampaguita.svg" width="96" alt="Sampaguita">
</p>

<h1 align="center">Sampaguita</h1>

<p align="center">Offline neuro-symbolic discrepancy engine for Philippine LGU Commission on Audit (COA) financial statements.</p>

<p align="center">
  <img src="docs/assets/landscape.svg" width="600" alt="">
</p>

Sampaguita reads COA statement workbooks and Executive Summary PDFs, classifies every statement row with a
multi-task Qwen3-0.6B head, accepts a figure only when an exact Decimal accounting identity or a raw-XML
re-read proves it, and reports the gaps it cannot explain. Everything runs offline against pinned, hashed inputs.

## Quick start

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -B run.py --check        # verify the BGE baseline archive, the expanded gold seal, the model weights
& $py -B run.py --dashboard    # rebuild the offline HTML reports
& $py -B run.py                # run the verification tests
& $py -B run.py --help         # every command
```

GPU steps (`run.py classifier ...`) run in `.venv-neural`. Always run Python with `-B`.

## Reports

Open in a browser, no server needed:

- [Discrepancy Review](results/dashboard/index.html) and [Municipality Profile](results/dashboard/Profile.html)
- Findings: [Extraction](results/dashboard/Extraction.html), [Audit Explanations](results/dashboard/Explanations.html), [Cagayan Anomalies](results/dashboard/Anomalies.html), [Region I](results/dashboard/Region1-Unsupervised.html)
- Model: [Comparison](results/dashboard/Comparison.html), [Benchmarks](results/dashboard/Benchmarks.html), [Proofs](results/dashboard/Proofs.html), [Gates and Freeze](results/dashboard/Gates.html)
- Project: [Blueprint](results/dashboard/Architecture.html), [Timeline](results/dashboard/Timeline.html), [Runbook](results/dashboard/Runbook.html)

Every report page lives in `results/dashboard`. Pages from earlier versions are retired into
`results/archive/legacyReports.zip`; `run.py --check` verifies it.

## Layout

```
run.py              the command line
sampaguita/         the engine (see docs/architecture.md)
verification/       tests, checks, portable package verifiers
docs/               architecture, runbook, conventions, protocols
results/            generated reports and recorded evidence
artifacts/          model weights, freezes, trained heads
reference/          reviewed reference tables
pathMap.json        every path moved in the naming cleanup, old to new
```

## Docs

- [Architecture](docs/architecture.md)
- [Runbook](docs/runbook.md)
- [Conventions](docs/conventions.md)
- [Blind validation protocol](docs/blind-validation-protocol.md)
