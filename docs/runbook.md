# Runbook

`run.py --help` lists every command. The examples use the two Python environments that
[Install.cmd](../Install.cmd) creates:

```powershell
$py = ".\.venv\Scripts\python.exe"
$neural = ".\.venv-neural\Scripts\python.exe"
```

## Read a workbook

```powershell
& $py -B run.py analyse "<workbook.xlsx>" ["<older workbook.xlsx>" ...]
```

It writes one offline page to `results/dashboard/analysed/`: what was read, what does not add up, and where to look. That
folder stays on your computer. Older workbooks of the same town give it a past to compare with. If the town, province or
year is not printed clearly, add `--town`, `--province` or `--year`.

## Check a change

```powershell
& $py -B run.py                        # the tests
& $py -B run.py --check                # the recorded evidence is unchanged
& $py -B -m ruff check --no-cache .
& $py -B run.py public-files           # no private details in shared files
& $py -B run.py stress-test            # changed layouts, wrong units and planted errors, needs the COA files
```

## Rebuild the results

These need the COA files, see [what is not in the repository](evidence.md).

```powershell
& $py -B run.py broken-totals          # printed totals that do not add up
& $py -B run.py read-figures           # every figure of every workbook, kept in cache/
& $py -B run.py where-to-look --test   # the clues, and how many planted errors they notice
& $py -B run.py teach-page             # the questions for accountants
& $py -B run.py website                # the numbers and pictures of the website
```

## Train the model

Training needs the COA files and an NVIDIA GPU with 6 GB of memory. Use a new name for `<tag>`, so the model in use is not
overwritten.

```powershell
& $py -B run.py wording-rows <tag>
& $neural -B run.py classifier --train --tag <tag> --recipe multitask --rows artifacts\model\<tag>\trainingRows.jsonl
& $py -B run.py wording-rows <tag> --judge
```

A new model replaces the one in use only if it reads the audited figures at least as well and makes no new mistakes.
