# Architecture

Sampaguita 2.5P turns COA statement workbooks into verified figures in five stages: integrity checks, a
layout-invariant parser, a multi-task Qwen3-0.6B classifier, a conformal and out-of-distribution gate, and an
exact-Decimal accounting judge. Findings are reconciled against Executive Summary PDFs and written as offline
HTML. The rendered blueprint is `results/dashboard/Architecture.html`.

## Packages

| Folder | Role |
|---|---|
| `sampaguita/core` | shared helpers (`shared.py`: money, CSV, hashing, result folders) and `movedPaths.py` |
| `sampaguita/readers` | workbook and PDF readers: worksheet decoding, column orientation, table layout, page text |
| `sampaguita/structure` | statement structure: the cascade, workbook panels, the independent cell re-read |
| `sampaguita/accounting` | Decimal accounting: the account solver, ledger replay, fund review, reconciliation |
| `sampaguita/model` | the 2.5P model layer: 22 + 1 class ontology, training labels and rows, the Qwen classifier, Mondrian conformal calibration, learning gates, grounded explanations |
| `sampaguita/blindValidation` | the pre-blind freeze, sealed write-once outputs, audit packages, the fresh blind run |
| `sampaguita/discovery` | anomaly ranking by account ratios and unknown-caption discovery (leads only) |
| `sampaguita/pdfReview` | Executive Summary checks: fiscal-year follow-up, published columns, revision traces |
| `sampaguita/reports` | `pages/`, `styles/`, `scripts/`, `assets/` are hand-written; `builders/` computes the data and fills the pages |
| `sampaguita/commands` | one function per `run.py` command |
| `verification/tests` | the test suite |
| `verification/checks` | source, cache and disk checks used by tests and commands |
| `verification/packages` | portable verifiers shipped inside the evidence ZIPs; they run as bare scripts |

## Data

| Folder | Contents |
|---|---|
| `data/towns` | official COA source files (names as published) |
| `reference/` | reviewed reference tables and input manifests |
| `artifacts/` | pinned Qwen3-0.6B weights, trained heads (`model/multitaskRecipe`), the freeze |
| `results/dashboard` | every report page and the development records |
| `results/regionOnePanel` | the Region I development panel and its lock |
| other `results/*` | recorded evidence behind the findings: extracted workbook figures, published summaries, revision traces, transfer review, source ledgers, broken totals and stress tests |
