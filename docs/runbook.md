# Runbook

```powershell
$py = ".\.venv\Scripts\python.exe"
$neural = ".\.venv-neural\Scripts\python.exe"
```

## Every change

```powershell
& $py -B run.py                        # verification tests
& $py -B run.py --check                # answer key seal, pre-blind freeze once written
& $py -B -m ruff check --no-cache .
& $py -B run.py disk-usage             # stays under 8 GB
& $py -B run.py stress-test            # changed layouts, wrong units and planted errors, results/stressTests/
& $py -B run.py broken-totals          # totals that do not add up, results/brokenTotals/; rebuild the dashboard after it
```

## Reports

```powershell
& $py -B run.py --dashboard            # results/dashboard/*.html
```

## Fresh blind validation

No freeze is active, so run `run.py freeze write` first. The commands:

```powershell
& $py -B run.py --blind ingest --inputs "<blind inputs folder>"
& $py -B run.py --blind first-pass
& $py -B run.py --blind rows
$env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"; $env:USE_HUB_KERNELS="NO"
& $neural -B run.py classifier --score artifacts\model\blind\rows.jsonl --out artifacts\model\blind\scores.npz --tag multitaskRecipe --all-folds
& $py -B run.py --blind v25p
& $py -B run.py --blind audit-package --dest "<blind audit folder>"
& $py -B run.py --blind audit-import --gold "<blind audit folder>\gold.json"
& $py -B run.py --blind score
& $py -B run.py --blind discover
& $py -B run.py --dashboard
```

## Model development

```powershell
& $py -B run.py training-rows
& $py -B run.py challenge-rows --tag multitaskRecipe
& $neural -B run.py classifier --train --tag multitaskRecipe --recipe multitask --rows artifacts\model\multitaskRecipe\rows.jsonl
& $py -B run.py develop
& $py -B run.py learning-gates
& $py -B run.py gates
& $py -B run.py freeze write           # only for a deliberate new freeze
```

## Statement reader and the owner's answers

The reader sees a whole statement and matches each line to a written meaning. It runs beside the deployed model and
replaces it only when every gate in `results/statementReader/gates.json` is true.

```powershell
& $py -B run.py reader-pages           # whole statements as pages, never an amount
& $neural -B run.py reader --train     # five folds of towns, about 8 minutes each
& $py -B run.py reader-challenges --build
& $neural -B run.py reader --challenges
& $neural -B run.py classifier --score artifacts\model\statementReader\challenges\wording.jsonl --out artifacts\model\statementReader\challenges\wordingDeployed.npz --tag multitaskRecipe
& $neural -B run.py classifier --score artifacts\model\statementReader\challenges\outside_final.jsonl --out artifacts\model\statementReader\challenges\outside_finalDeployed.npz --tag multitaskRecipe --all-folds
& $py -B run.py reader-challenges      # both models on the same lines, and the gates
```

COA's observations and the Teach page:

```powershell
& $py -B run.py observations           # cut word for word from the summary PDFs, reference/coaObservations.jsonl
& $py -B run.py observation-types      # which kind of problem each one describes
& $py -B run.py town-history           # years that are unusual for their own town, a reading order and never a finding
& $py -B run.py answer-key             # Sampaguita's findings beside COA's, results/answerKey/comparison.json
& $py -B run.py owner-questions        # what Teach.html asks; run --dashboard after it
& $py -B run.py feedback "<Downloads>\sampaguita-answers.json"
```

After `feedback`, run `observation-types` again and retrain the reader: both learn from the answers.
