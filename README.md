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

**This is a development preview.** It works on the Cagayan and Region I statements it was built on. It has not been
tested on any other region, and no accountant or auditor has checked its answer key yet.

**A finding needs an explanation. It is not proof of wrongdoing.** Check the original COA report before drawing any
conclusion. Sampaguita is independent and is not affiliated with the Commission on Audit.

## What is known so far

| Check | Result |
|---|---|
| Audited figures, Region I development set | 298 of 308 right, the other 10 rightly left blank, 0 wrong |
| Two digits swapped on purpose, typed numbers only | 234 of 247 found |
| False alarms on 33 clean workbooks | 0 |
| Reworded lines the model accepts | 73 of 528, so it misses figures in unfamiliar statements |
| Company wording | 634 of 1,347 figures read, the rest left blank. Not ready |
| Two lines exchanged in one group | About 3 in 10 noticed |

The answer key was reviewed by AI only, and the errors were planted by us. A newer reader was built and refused because
it failed a safety check. [Findings and next plans](docs/findings-and-next-plans.md) has the full list, including what
does not work.

## Set up

You need Windows and Python 3.13.

```powershell
git clone https://github.com/m-njp/sampaguita.git
cd sampaguita
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B run.py
```

The last command runs the tests. Tests that need files outside the repository are skipped and say which file is missing.
Always run Python with `-B`.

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
py -3.13 -m venv .venv-neural
.\.venv-neural\Scripts\python.exe -m pip install --no-cache-dir --no-compile -r requirements-neural.txt
.\.venv\Scripts\python.exe -B run.py fetch-model
```

`fetch-model` downloads Qwen3-0.6B (1.5 GB) from Hugging Face at a fixed revision and checks every file. The heads
trained for Sampaguita are attached to the [releases](https://github.com/m-njp/sampaguita/releases). Unpack them in the
project folder.

## Reports

Open [results/dashboard/index.html](results/dashboard/index.html) from your copy in a browser. No server is needed. Links
from a finding to its COA file work once you have added that file.

## Layout

```
run.py              the command line, run.py --help lists every command
sampaguita/         the engine
verification/       tests and checks
docs/               architecture, runbook, conventions, plans
reference/          reviewed reference tables
results/            reports and recorded results
data/               links and hashes of the COA files
pathMap.json        where files named in sealed records live now
```

## Docs

- [Findings and next plans](docs/findings-and-next-plans.md)
- [Architecture](docs/architecture.md)
- [Runbook](docs/runbook.md)
- [Conventions](docs/conventions.md)
- [What is not in the repository](docs/evidence.md)
- [How to contribute](CONTRIBUTING.md)

## License

[Apache 2.0](LICENSE). Credits are in [NOTICE](NOTICE).
