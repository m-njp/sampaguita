import hashlib
import json
from pathlib import Path

RECORD = Path("website/src/data/sources.json")
RESULTS = (
    "data/towns/finances/documents.csv",
    "reference/cagayanZipCodes.csv",
    "results/brokenTotals/records.json",
    "results/extractionArchive/evidence.csv",
    "results/graphBinder/benchmark.json",
    "results/graphBinder/regionTwo.json",
    "results/graphBinder/websiteReadings.json",
    "results/publishedSummaries/summary_position.csv",
    "results/stressTests/layoutStress.json",
    "results/summaryGaps/gaps.json",
)
CODE = (
    "sampaguita/accounting/brokenTotals.py",
    "sampaguita/accounting/yearContinuity.py",
    "sampaguita/structure/mathGraph.py",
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
