# Runbook

`run.py --help` lists every command. The examples use the Python environment that [Install.cmd](../Install.cmd) creates:

```powershell
$py = ".\.venv\Scripts\python.exe"
```

## Read a workbook

```powershell
& $py -B run.py analyse "<workbook.xlsx>" ["<older workbook.xlsx>" ...]
```

It writes one offline page to `results/dashboard/analysed/`: what was read, what does not add up, and where to look. That
folder stays on your computer. Older workbooks of the same town give it a past to compare with. If the town, province or
year is not printed clearly, add `--town`, `--province` or `--year`.

To write one report for each town and year in a folder, name the folder and add `--each`:

```powershell
& $py -B run.py analyse "<folder>" --each
```

The local model names the accounts, which takes about 40 seconds for each workbook. Without the model, the command stops.
Add `--engine rules` to read with fixed account names only. Lines in unusual words then stay blank.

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
& $py -B run.py website --read         # let the local model read the five statements shown on the website
& $py -B run.py website                # the numbers and pictures of the website
```

The first `where-to-look` also lets the local model read every known workbook, which takes hours. You can stop it, and the next
run goes on where it ended. `--most 20` reads at most 20 more workbooks, and `--engine rules` reads none.

## Check the local model

Qwen3.5-4B runs on this computer and answers nobody else. It needs Windows and an NVIDIA GPU with 6 GB of memory.
It says which row of each statement holds which account, and exact arithmetic on the same sheet accepts or refuses each
answer. The model never sees an amount in that question.

```powershell
& $py -B run.py fetch-local-model          # download the model and its server, 4.9 GB
& $py -B run.py llm-check                  # check every file, then ask questions with known answers
& $py -B run.py llm-check --anti-lobotomy  # measure the five abilities a trained adapter must keep
& $py -B run.py llm-check --bench-layers   # compare speed and graphics memory
& $py -B run.py graph-benchmark            # test it on the answer keys, reworded lines and nonsense, several hours, can be stopped and continued
& $py -B run.py graph-benchmark --score    # show what has been measured so far
```

## Ask the local model about the reports

```powershell
& $py -B run.py audit-chat "<town>" --year <year>            # ask questions; a workbook or PDF of the town works too
& $py -B run.py audit-chat "<town>" --question "<question>"  # one question, one answer
& $py -B run.py lead-briefs "<town>" --year <year>           # what Where to Look found, in plain words, with the cell to open
& $py -B run.py restatement-audit --all --vision             # why figures were printed differently a year later, if the summaries say so
& $py -B run.py restatement-audit --benchmark --vision       # compare that with the passages a person reviewed
```

`audit-chat` finds the workbook, the Executive Summary and the years beside it by itself. A new PDF works too: it joins the
reports of its town for that one talk and is not saved. If it does not clearly name its town or year, add `--town` and
`--year`.

What `restatement-audit` says is a lead, not a finding. On sentences it had never seen, it found 14 of 20 real reasons and took
2 of 20 others for a reason. "Not disclosed" therefore means that somebody should read the page.

An answer is shown only when
its amounts stand in the files, its cells were read again and its quotes were found word for word. Otherwise it says that no
answer passed. The last line of each answer says how it was made: `llm_verified`, `llm_repaired_verified` after a
correction, `symbolic_only_explicit_flag` without the model, or `abstained_unverified`. These checks prove the amounts and
quotes, not every word around them, so open the named cell or page before you use an answer.

Each run leaves a record of what the model read and answered, in `cache/traces/` or in the `traces` folder beside its results.
These folders stay on your computer.
