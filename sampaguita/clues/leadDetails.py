import re

from sampaguita.clues.expectedAmounts import judged
from sampaguita.clues.matchingFigures import settled

LINES_SHOWN = 3
SMALLEST_SHARE = 0.1
SUMS = re.compile(r"\btotals?\b|\bsurplus\b|\bdeficit\b|\bbalance\b|\bnet cash\b|^current operating expenses$|^government equity$|^revenue$")


def slot_of(printed):
    return printed["statement"], printed["name"], printed["fund"], printed["measure"]


def main_clue(place):
    return place["clues"][0]


def history(contents, report, line):
    out = []
    for (province, town, year), slots in sorted(contents.reports.items()):
        if (province, town) == report[:2] and (printed := slots.get((*line, 0))) and (amount := settled(printed)) is not None:
            out.append([year, amount])
    return out


def expected_range(verdicts, line):
    verdict = verdicts.get(line)
    return {name: round(verdict[name], 2) for name in ("low", "expected", "high")} if verdict else None


def differences(contents, verdicts, report, clue):
    statement, _, fund, _ = slot_of(clue["printed"][-1])
    province, town, year = report
    slots, before = contents.reports[report], contents.reports.get((province, town, year - 1), {})
    age = 1 if clue["kind"] == "last year changed" else 0
    for place, printed in slots.items():
        if place[0] != statement or place[2] != fund or place[3] != "amount" or place[4] != age:
            continue
        now = settled(printed)
        if age:
            old = before.get((*place[:4], 0))
            then = settled(old) if old else None
        else:
            then = verdicts[place[:4]]["expected"] if place[:4] in verdicts else None
        if now is not None and then is not None:
            yield printed[0], now - then


def moved_with(contents, verdicts, report, clue):
    if clue["kind"] not in ("far from expected", "last year changed"):
        return []
    figure = clue["printed"][-1]
    every = list(differences(contents, verdicts, report, clue))
    own = next((entry for entry in every if entry[0]["name"] == figure["name"]), None)
    if not own:
        return []
    element, gap = own[0]["element"], own[1]
    lines = [
        dict(caption=line["caption"], amount=round(difference, 2))
        for line, difference in every
        if line["name"] != figure["name"]
        and line["element"] == element
        and not SUMS.search(line["name"])
        and difference * gap > 0
        and SMALLEST_SHARE * abs(gap) <= abs(difference) <= abs(gap)
    ]
    return sorted(lines, key=lambda line: -abs(line["amount"]))[:LINES_SHOWN]


def add_details(contents, expected, records):
    for record in records:
        report = record["province"], record["town"], record["year"]
        verdicts = {judgement[0][:4]: judgement[-1] for judgement in judged(contents, expected, report)} if record["places"] else {}
        for place in record["places"]:
            clue = main_clue(place)
            line = slot_of(clue["printed"][-1])
            place["history"] = history(contents, report, line)
            place["expected"] = expected_range(verdicts, line)
            place["moved_with"] = moved_with(contents, verdicts, report, clue)
    return records
