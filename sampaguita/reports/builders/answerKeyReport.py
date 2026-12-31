"""How far Sampaguita's findings agree with what COA itself wrote about the same town and year.

A finding built on a COA observation is left out, because it would agree with its own source. Chance is measured by
exchanging towns inside each year, so a busy year cannot look like agreement.
"""

import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import numpy as np

OBSERVATIONS = Path("reference/coaObservations.jsonl")
TYPES = Path("reference/observationTypes.json")
TYPED = Path("results/answerKey/observationTypes.json")
OUT = Path("results/answerKey/comparison.json")
HISTORY = Path("results/answerKey/townHistory.json")
FROM_COA = "Fund Transfer"
UNUSUAL = 0.9
SHUFFLES = 5000
SEED = 20261231
SMALLEST_AMOUNT = Decimal(1000)


def independent(findings):
    """Findings drawn from figures alone, not from what COA wrote about them."""
    return [item for item in findings if item["kind"] != FROM_COA]


def by_town_year(records):
    out = defaultdict(list)
    for record in records:
        out[record["town"], record["year"]].append(record)
    return out


def overlap(flagged, observed, universe, shuffles=SHUFFLES):
    """Share of flagged town-years where COA wrote an observation, against the share expected by chance."""
    flags = sorted(set(flagged) & set(universe))
    if not flags:
        return dict(flagged=0)
    years = defaultdict(list)
    for town, year in universe:
        years[year].append(town)
    hits = sum(place in observed for place in flags)
    chooser = np.random.default_rng(SEED)
    counts = defaultdict(int)
    for _, year in flags:
        counts[year] += 1
    draws = np.zeros(shuffles)
    for year, count in counts.items():
        marks = np.array([(town, year) in observed for town in years[year]])
        draws += np.array([chooser.permutation(marks)[:count].sum() for _ in range(shuffles)])
    return dict(
        flagged=len(flags),
        with_observation=hits,
        rate=round(hits / len(flags), 4),
        by_chance=round(float(draws.mean()) / len(flags), 4),
        chance_of_this_or_more=round(float((1 + (draws >= hits).sum()) / (1 + shuffles)), 4),
    )


def same_amounts(findings, observations):
    """Findings whose peso amount COA printed to the centavo in an observation about the same town, in that year or the next two."""
    printed = defaultdict(list)
    for record in observations:
        for amount in record["amounts"]:
            printed[record["town"], Decimal(amount)].append(record)
    out = []
    for item in findings:
        amount = abs(Decimal(item["amount"])) if item.get("amount") else Decimal(0)
        matches = [record for record in printed[item["town"], amount] if 0 <= record["year"] - item["year"] <= 2]
        if amount >= SMALLEST_AMOUNT and matches:
            out.append(dict(town=item["town"], year=item["year"], title=item["title"], amount=str(amount), observation=matches[0]["id"]))
    return out


def compare(findings):
    observations = [json.loads(line) for line in OBSERVATIONS.read_text(encoding="utf8").splitlines()]
    typed = json.loads(TYPED.read_text(encoding="utf8"))
    types = json.loads(TYPES.read_text(encoding="utf8"))
    universe = {(record["town"], record["year"]) for record in observations}
    own = [item for item in independent(findings) if (item["town"], item["year"]) in universe]
    groups = {
        "could be visible in a statement": {name for name, entry in types.items() if entry["visible"] != "no"},
        **{entry["name"]: {name} for name, entry in types.items() if entry["visible"] != "no"},
    }
    history = json.loads(HISTORY.read_text(encoding="utf8"))
    unusual = [item for item in history if item["rank"] >= UNUSUAL and (item["town"], item["year"]) in universe]
    kinds = {"any finding": own, "unusual against its own history": unusual, **by_kind(own)}
    result = dict(
        reports=len(universe),
        observations=len(observations),
        types={entry["name"]: sum(item["type"] == name for item in typed.values()) for name, entry in types.items()},
        independent_findings=len(own),
        same_amount=same_amounts(own, observations),
        agreement={
            group: {
                kind: overlap(
                    {(item["town"], item["year"]) for item in items},
                    {(record["town"], record["year"]) for record in observations if typed[record["id"]]["type"] in names},
                    universe,
                )
                for kind, items in kinds.items()
            }
            for group, names in groups.items()
        },
    )
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return result


def by_kind(findings):
    out = defaultdict(list)
    for item in findings:
        out[item["title"]].append(item)
    return {title: items for title, items in sorted(out.items(), key=lambda entry: -len(entry[1])) if len(items) >= 8}
