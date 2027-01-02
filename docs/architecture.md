# Architecture

Sampaguita 2.5P reads a COA statement workbook in five steps:

1. **Check the files.** Every source file must match its recorded hash.
2. **Read the sheets.** Columns, years, funds and headings are found wherever they stand.
3. **Name the lines.** Qwen3-0.6B chooses among 22 accounts or "none". It never receives a peso amount.
4. **Stay silent when unsure.** A line that is unusual, or that fits more than one account, stays blank.
5. **Let arithmetic decide.** A figure is accepted only when exact sums or a second reading of the cell support it.

The findings are compared with the Executive Summary PDFs and kept as results. `run.py analyse` writes one page for a workbook, which opens without a server.

`run.py analyse --engine graph` is a second way through steps 3 to 5, off by default. Arithmetic first finds which rows add
up to which, without reading a word. Qwen3.5-4B then sees the whole sheet without its amounts and says which row holds which
account. The same arithmetic, and a second look at the words alone, accept or refuse each answer.

Two things stand beside these steps and never change a figure. **Where to Look** points at pages that are unusual.
**Likely, Please Check** suggests what a blank line means when two separately trained models agree.

## Packages

| Folder | Role |
|---|---|
| `sampaguita/core` | shared helpers (`shared.py`: money, CSV, hashing, result folders) and `movedPaths.py` |
| `sampaguita/readers` | workbook and PDF readers: worksheet decoding, column orientation, table layout, page text |
| `sampaguita/structure` | statement structure: the cascade, the graph of sums, workbook panels, sheets without a title, the independent cell re-read |
| `sampaguita/facts` | every figure of every sheet with its cell, in one rebuildable store (`cache/`) |
| `sampaguita/clues` | eight kinds of clues over those figures, and where they say to look, with short briefs by the local model. Suspicions only, never findings |
| `sampaguita/accounting` | Decimal accounting: the account solver, ledger replay, fund review, reconciliation |
| `sampaguita/model` | everything the model needs: the account list, training rows, the Qwen classifier and statement reader, the limits that keep it silent (conformal calibration), suggested meanings, explanations tied to a quote |
| `sampaguita/blindValidation` | the pre-blind freeze, sealed write-once outputs, audit packages, the fresh blind run |
| `sampaguita/discovery` | anomaly ranking by account ratios and unknown-caption discovery (leads only) |
| `sampaguita/pdfReview` | Executive Summary checks: fiscal-year follow-up, published columns, revision traces, and whether a summary says why a figure changed |
| `sampaguita/reports` | the page of `run.py analyse` and the Teach page. `pages/`, `styles/` and `scripts/` are hand-written, `builders/` fills them, and the colors, fonts and sizes come from `website/` |
| `sampaguita/website` | writes the numbers, pictures and code excerpts of the website from the saved results |
| `website` | the website itself: `src/words` holds the text, `src/components` the parts, `src/styles` the design, `src/data` what `run.py website` wrote |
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
| `results/dashboard` | the Teach page, the pages of `run.py analyse` and the development records |
| `results/regionOnePanel` | the Region I development panel and its lock |
| other `results/*` | recorded evidence behind the findings: extracted workbook figures, published summaries, revision traces, transfer review, source ledgers, broken totals and stress tests |
