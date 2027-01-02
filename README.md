<p align="center">
  <img src="docs/assets/sampaguita.svg" width="96" alt="Sampaguita">
</p>

<h1 align="center">Sampaguita</h1>

<p align="center">Offline neuro-symbolic discrepancy engine for Philippine LGU Commission on Audit (COA) financial statements.</p>

<p align="center">
  <img src="docs/assets/landscape.svg" width="600" alt="">
</p>

Sampaguita reads COA statement workbooks and Executive Summary PDFs and looks for figures that do not add up. A small
language model on your own computer (Qwen3.5-4B) proposes which line holds which account. It sees the lines without their
amounts. Exact arithmetic and a second reading of the cell must agree before a figure is accepted, and anything unsupported
stays blank.

It also shows **where to look**. Every figure in a workbook is compared with the other pages of the same report, with the
town's past and with other towns. Each place to look comes with the reason in one sentence and the cell to open.

**This is a development preview.** It works on the Cagayan and Region I statements it was built on. It has not been
tested on any other region, and no accountant or auditor has checked its answer key yet.

**A finding needs an explanation.** Check the original COA report before drawing any conclusion. Sampaguita is independent and is not affiliated with the Commission on Audit.

## Accuracy

| Check | Result |
|---|---|
| Figures read from 33 Region I statements, against the answer key | 305 of 308 right, 3 left blank, 0 wrong |
| Main totals read from 238 Cagayan statements, against COA's own summaries | 1,068 of 1,174 equal, 68 differ, 38 left blank |
| Two digits swapped, typed numbers only | 234 of 247 found |
| False alarms on 33 clean workbooks | 0 |
| One page changed by 30% | 238 of 240 noticed |

The errors were planted for these tests, and the answer key was reviewed by AI only. COA's summaries often count transfers in revenue and
expenses, so those totals are compared with the transfers added. Where a total differs, an older reader found the same amount in the workbook.
The model can leave a figure blank in one run and read it in the next.

## Known limits

- **Unfamiliar wording:** about 9 in 10 lines worded in a new way get the right name in the test, and the rest stay blank. A person still has
  to check those names.
- **Errors that still add up:** two lines exchanged in one group are noticed about 3 times in 10. Personnel costs booked as other expenses
  are noticed about half the time.
- **Where to look is a reading order:** unusual is not wrong. It does not predict what COA writes in its reports.
- **Municipal statements only:** it is not ready for companies.

## Set up

You need Windows and Python 3.13.

```powershell
git clone https://github.com/m-njp/sampaguita.git
cd sampaguita
.\Install.cmd
```

To run the tests, use `.\.venv\Scripts\python.exe -B run.py`. Tests that need files
outside the repository are skipped and say which file is missing. Always run Python with `-B`.

### Add the COA files

COA's website does not accept automatic downloads, so this step uses your browser. List the official links, download the
files, then let Sampaguita recognise each one by its hash and put it in place.

```powershell
.\.venv\Scripts\python.exe -B run.py add-data --town Alcala --year 2015
.\.venv\Scripts\python.exe -B run.py add-data --town Alcala --year 2015 --from "$HOME\Downloads"
```

### Add the model

It takes an NVIDIA GPU with 6 GB of memory and about 5 GB of disk.

```powershell
.\Install.cmd model
```

It downloads Qwen3.5-4B from Hugging Face and the llama.cpp server from GitHub, and checks every file by its hash. You do
not have to train anything. Without the model, add `--engine rules` when you read a workbook. Sampaguita then knows only the
usual account names, and lines in other words stay blank.

## Read your own workbook

```powershell
.\.venv\Scripts\python.exe -B run.py analyse "$HOME\Downloads\statements.xlsx"
```

It takes about 40 seconds and writes one page that opens in a browser: what was read, which totals do not add up, and
where to look. Nothing leaves your computer. Add older workbooks of the same town to compare it with its own past. It is
made for COA statements in Excel, not for company reports.

## Layout

```
run.py              the command line, run.py --help lists every command
sampaguita/         the engine
verification/       tests and checks
website/            the website
docs/               architecture, runbook, conventions
reference/          reviewed reference tables
results/            recorded results
data/               links and hashes of the COA files
pathMap.json        where files named in sealed records live now
```

## Docs

- [Architecture](docs/architecture.md)
- [Runbook](docs/runbook.md)
- [Conventions](docs/conventions.md)
- [What is not in the repository](docs/evidence.md)
- [How to contribute](CONTRIBUTING.md)

## License

[Apache 2.0](LICENSE). Credits are in [NOTICE](NOTICE).
