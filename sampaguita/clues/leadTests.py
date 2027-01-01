import json

from sampaguita.clues import plantedErrors
from sampaguita.core.shared import RESULTS

OUT = RESULTS / "whereToLook" / "tests.json"
MARKED = ("Unusual", "Very Unusual")


def against_coa(records):
    from sampaguita.reports.builders.answerKeyReport import OBSERVATIONS, TYPED, TYPES, overlap

    observations = [json.loads(line) for line in OBSERVATIONS.read_text(encoding="utf8").splitlines()]
    typed = json.loads(TYPED.read_text(encoding="utf8"))
    visible = {name for name, entry in json.loads(TYPES.read_text(encoding="utf8")).items() if entry["visible"] != "no"}
    universe = {(record["town"], record["year"]) for record in observations} & {
        (record["town"], record["year"]) for record in records if record["province"] == "Cagayan" and record["level"] != "Can't Tell"
    }
    marked = {(record["town"], record["year"]) for record in records if record["province"] == "Cagayan" and record["level"] in MARKED}
    observed = {(record["town"], record["year"]) for record in observations if typed[record["id"]]["type"] in visible}
    return overlap(marked, observed, universe) | dict(reports=len(universe))


def run(contents, records):
    result = dict(planted=plantedErrors.test_errors(contents), coa=against_coa(records))
    OUT.write_text(json.dumps(result, indent=1) + "\n", encoding="utf8", newline="\n")
    return result
