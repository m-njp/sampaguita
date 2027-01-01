# Contributing

Help is welcome, and you do not have to write code. The most useful things right now:

- **You know COA accounting:** answer the questions in `results/dashboard/Teach.html` and attach the saved answers to an
  issue. "Not Sure" is a fine answer.
- **You found a wrong finding:** open an issue with the town, the year and what the original report says.
- **You write Python:** pick an open [issue](https://github.com/m-njp/sampaguita/issues) or one of the
  [known limits](README.md#known-limits).

## Making a change

1. Fork the repository and start a branch from `testing`. Any short, clear name will do.
2. Make the change, with a test when it fixes a bug or changes a figure.
3. Run the checks below.
4. Open a pull request into `testing` and say in your own words what changed. There is no form to fill in.

`testing` holds the next version. `main` only receives `testing` when a version is released.

```powershell
.\.venv\Scripts\python.exe -B run.py
.\.venv\Scripts\python.exe -B -m ruff check --no-cache .
.\.venv\Scripts\python.exe -B run.py public-files
```

To check for private files before every push, turn on the hook once:

```powershell
git config core.hooksPath .githooks
```

## Please keep

- The model proposes and arithmetic decides. An unproven figure stays blank.
- No peso amount goes into a model prompt, and no town, file or cell is hard-coded.
- Recorded results and reference tables are evidence. If one looks wrong, open an issue instead of editing it.
- Pinned versions in `requirements*.txt` stay as they are, because recorded results depend on them.
- Do not add COA workbooks, PDFs, model weights or anything with personal details.

[Conventions](docs/conventions.md) covers naming and structure. Contributions are accepted under the Apache 2.0 license.
