# Architecture

Sampaguita 2.5P reads a COA statement workbook in five steps:

1. **Check the files.** Every source file must match its recorded hash.
2. **Read the sheets.** Columns, years, funds and headings are found wherever they stand.
3. **Find the sums.** Arithmetic finds which rows add up to which, without reading a word.
4. **Name the rows.** Qwen3.5-4B, on this computer, sees the whole sheet without its amounts and says which row holds which of
   22 accounts. It never receives a peso amount in that question.
5. **Let arithmetic decide.** The same sums, and a second look at the words alone, accept or refuse each answer. A refused
   answer stays blank, and every accepted cell is read a second time.

The findings are compared with the Executive Summary PDFs and kept as results. `run.py analyse` writes one page for a workbook, which opens without a server.

`run.py analyse --engine rules` reads without the model. Fixed account names then take the place of step 4, so a line in
unusual words stays blank, and the output says `symbolic_only_explicit_flag`. Sampaguita never switches to it by itself: when
the model is missing, the command stops and says so.

Two things stand beside these steps and never change a figure. **Where to Look** points at pages that are unusual.
**Likely Meanings** lists what the model read in lines that the fixed names do not know.

## Packages

| Folder | Role |
|---|---|
| `sampaguita/core` | shared helpers (`shared.py`: money, CSV, hashing, result folders) and `movedPaths.py` |
| `sampaguita/readers` | workbook and PDF readers: worksheet decoding, column orientation, table layout, page text |
| `sampaguita/structure` | statement structure: the cascade, the graph of sums, workbook panels, sheets without a title, the independent cell re-read |
| `sampaguita/facts` | every figure of every sheet with its cell, in one rebuildable store (`cache/`) |
| `sampaguita/clues` | eight kinds of clues over those figures, and where they say to look, with short briefs by the local model. Suspicions only, never findings |
| `sampaguita/accounting` | Decimal accounting: the account solver, the binder that joins the model's answers with the sums, ledger replay, fund review |
| `sampaguita/model` | everything around the model: the account names, the local server, the tools it may use, the chat, and its health checks |
| `sampaguita/blindValidation` | the pre-blind freeze, sealed write-once outputs, audit packages, the fresh blind run |
| `sampaguita/discovery` | anomaly ranking by account ratios and unknown-caption discovery (leads only) |
| `sampaguita/pdfReview` | Executive Summary checks: fiscal-year follow-up, published columns, revision traces, and whether a summary says why a figure changed |
| `sampaguita/reports` | the page of `run.py analyse` and the Teach page. `pages/`, `styles/` and `scripts/` are hand-written, `builders/` fills them, and the colors, fonts and sizes come from `website/` |
| `sampaguita/website` | writes the numbers, pictures and code excerpts of the website from the saved results |
| `website` | the website itself: `src/words` holds the text, `src/components` the parts, `src/styles` the design, `src/data` what `run.py website` wrote |
| `sampaguita/commands` | one function per `run.py` command |
| `verification/tests` | the test suite |
| `verification/checks` | source, cache and disk checks used by tests and commands |
| `verification/packageReview.py` | compares each evidence ZIP with the saved files and runs the verifier sealed inside it |

## Data

| Folder | Contents |
|---|---|
| `data/towns` | official COA source files (names as published) |
| `reference/` | reviewed reference tables and input manifests |
| `artifacts/` | pinned Qwen3.5-4B weights and their server, the test lines of the benchmark, the freeze |
| `results/dashboard` | the Teach page, the pages of `run.py analyse` and the development records |
| `results/regionOnePanel` | the Region I development panel and its lock |
| other `results/*` | recorded evidence behind the findings: extracted workbook figures, published summaries, revision traces, transfer review, source ledgers, broken totals and stress tests |
