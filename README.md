<p align="center">
  <img src="docs/assets/sampaguita.svg" width="96" alt="Sampaguita">
</p>

<h1 align="center">Sampaguita</h1>

<p align="center">Offline neuro-symbolic discrepancy engine for Philippine LGU Commission on Audit (COA) financial statements.</p>

<p align="center">
  <img src="docs/assets/landscape.svg" width="600" alt="">
</p>

Sampaguita reads COA statement workbooks and Executive Summary PDFs and looks for figures that do not add up. A small
language model (Qwen3-0.6B) proposes what each line means. Exact arithmetic or a second reading of the cell must support
a figure before it is accepted, and anything unsupported stays blank. The model never receives a peso amount.

It also shows **where to look**. Every figure in a workbook is compared with the other pages of the same report, with the
town's past and with other towns. The result is a map of towns and years, with the reason in one sentence and the cell to
open.

**This is a development preview.** It works on the Cagayan and Region I statements it was built on. It has not been
tested on any other region, and no accountant or auditor has checked its answer key yet.

**A finding needs an explanation. It is not proof of wrongdoing.** Check the original COA report before drawing any
conclusion. Sampaguita is independent and is not affiliated with the Commission on Audit.

## Accuracy

| Check | Result |
|---|---|
| Figures read from Region I statements | 298 of 308 right, 10 left blank, 0 wrong |
| Two digits swapped, typed numbers only | 234 of 247 found |
| False alarms on 33 clean workbooks | 0 |
| One page changed by 30% | 238 of 240 noticed by the map |

The errors were planted for these tests, and the answer key was reviewed by AI only.

## Known limits

- **Unfamiliar wording:** a line worded in a new way is usually left blank. Sampaguita may suggest a meaning, which a person has to check.
- **Errors that still add up:** two lines exchanged in one group are noticed about 3 times in 10. Personnel costs booked as other expenses
  are noticed about half the time.
- **The map is a reading order:** unusual is not wrong. Its marks do not predict what COA writes in its reports.
- **Municipal statements only:** it is not ready for companies.

## Set up

You need Windows and Python 3.13.

```powershell
git clone https://github.com/m-njp/sampaguita.git
cd sampaguita
.\Install.cmd
```

That is enough to read a workbook. To run the tests, use `.\.venv\Scripts\python.exe -B run.py`. Tests that need files
outside the repository are skipped and say which file is missing. Always run Python with `-B`.

### Add the COA files

COA's website does not accept automatic downloads, so this step uses your browser. List the official links, download the
files, then let Sampaguita recognise each one by its hash and put it in place.

```powershell
.\.venv\Scripts\python.exe -B run.py add-data --town Alcala --year 2015
.\.venv\Scripts\python.exe -B run.py add-data --town Alcala --year 2015 --from "$HOME\Downloads"
```

### Add the model

Only needed to classify new statements or to train. It takes an NVIDIA GPU with 6 GB of memory and about 6 GB of disk.

```powershell
.\Install.cmd model
```

It downloads the GPU packages, Qwen3-0.6B (1.5 GB) from Hugging Face, and what Sampaguita was trained to add to it (39 MB)
from the [releases](https://github.com/m-njp/sampaguita/releases). Every model file is checked by its hash. You do not have
to train anything.

## Read your own workbook

```powershell
.\.venv\Scripts\python.exe -B run.py analyse "$HOME\Downloads\statements.xlsx"
```

It takes about half a minute and writes one page that opens in a browser: what was read, which totals do not add up, and
where to look. Nothing leaves your computer. Add older workbooks of the same town to compare it with its own past. It is
made for COA statements in Excel, not for company reports.

## Reports

Open [results/dashboard/index.html](results/dashboard/index.html) from your copy in a browser. It starts with the map, and
the Discrepancy Review lists the 294 findings. No server is needed. Links to a COA file work once you have added that file.

## Layout

```
run.py              the command line, run.py --help lists every command
sampaguita/         the engine
verification/       tests and checks
docs/               architecture, runbook, conventions
reference/          reviewed reference tables
results/            reports and recorded results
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
