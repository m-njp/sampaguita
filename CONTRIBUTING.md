# Contributing

The most useful things right now:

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

To check for private files and an outdated website before every push, turn on the hook once:

```powershell
git config core.hooksPath .githooks
```

## Updating the website

The website in `website/` needs Node 24. Every number on it is written from the saved results, never by hand. The words are
in `website/src/words`, and the colors and sizes in `website/src/styles/tokens.css`.

```powershell
npm --prefix website ci
.\.venv\Scripts\python.exe -B run.py website
npm --prefix website run build
npm --prefix website test
```

`run.py website` needs the COA files and the model answers on your computer. `run.py website --check` only tells
whether the website still shows the saved results, and works everywhere. GitHub publishes the website after each merge into
`testing`.

## Please keep

- The model proposes and arithmetic decides. An unproven figure stays blank.
- No peso amount goes into a model prompt, and no town, file or cell is hard-coded.
- Recorded results and reference tables are evidence. If one looks wrong, open an issue instead of editing it.
- Pinned versions in `requirements*.txt` stay as they are, because recorded results depend on them.
- Do not add COA workbooks, PDFs, model weights or anything with personal details.

[Conventions](docs/conventions.md) covers naming and structure. Contributions are accepted under the Apache 2.0 license.
