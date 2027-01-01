import hashlib
import json
from pathlib import Path

RECORD = Path("website/src/data/sources.json")
RESULTS = (
    "artifacts/model/decisions_v25p.json",
    "artifacts/qwen3-0.6b/config.json",
    "data/towns/finances/documents.csv",
    "reference/cagayanZipCodes.csv",
    "results/brokenTotals/records.json",
    "results/dashboard/development/training_multitaskRecipe.json",
    "results/publishedSummaries/summary_position.csv",
    "results/statementReader/gates.json",
    "results/stressTests/layoutStress.json",
)
CODE = (
    "sampaguita/accounting/brokenTotals.py",
    "sampaguita/accounting/yearContinuity.py",
    "sampaguita/model/rowPrompts.py",
)


def _fingerprint(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def fingerprints():
    names = [*RESULTS, *CODE, *(path.as_posix() for path in sorted(Path("sampaguita/website").glob("*.py")))]
    return {name: _fingerprint(Path(name)) for name in names if Path(name).is_file()}


def check():
    saved = json.loads(RECORD.read_text(encoding="utf8"))
    changed = [name for name, value in fingerprints().items() if saved.get(name) != value]
    if changed:
        raise SystemExit("The website is older than these files:\n" + "\n".join(changed) + "\nUpdate it: python -B run.py website")
    print("The website shows the saved results")
