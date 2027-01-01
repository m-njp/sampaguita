"""Clues brought together: which places in which reports deserve a look first."""

import json
from collections import defaultdict

from sampaguita.clues import contradictions, expectedAmounts, propertyFlow
from sampaguita.clues.leadDetails import add_details
from sampaguita.clues.reportContents import Contents, figures_of
from sampaguita.core.shared import RESULTS

OUT = RESULTS / "whereToLook" / "leads.json"
CONTRADICTIONS = ("pages disagree", "another town's page", "last year changed", "over the budget")
LEVELS = ("Can't Tell", "As Expected", "Unusual", "Very Unusual")
READABLE = ("position", "performance", "cash", "changes", "budget")
FEWEST_STATEMENTS = 2
AGREES = 0.02
SAME_FIGURE = {propertyFlow.KIND: "far from expected"}


def collect(contents, reports=None, expected=None):
    """Every clue by report. Clues from comparing whole pages are only looked for when no report is singled out."""
    out = defaultdict(list)
    pages = expected is None
    expected = expected or expectedAmounts.Expected(contents.reports)
    wanted = set(contents.reports) if reports is None else set(reports)
    for report in wanted:
        out[report] += contradictions.pages_disagree(contents, report)
        out[report] += contradictions.last_year_changed(contents, report)
        out[report] += expectedAmounts.far_from_expected(contents, expected, report)
        out[report] += expectedAmounts.money_moved(contents, expected, report)
        out[report] += expectedAmounts.repeated_page(contents, report)
        out[report] += propertyFlow.property_not_explained(contents, expected.unexplained, report)
    for item in contradictions.copied_pages(contents.figures) + contradictions.over_budget(contents.figures) if pages else []:
        report = item["province"], item["town"], item["year"]
        if report in wanted:
            out[report].append(item)
    return out


def places(contents, clues, size):
    """Clues about one quantity together, each with its level, the most telling first."""
    groups = defaultdict(list)
    for item in clues:
        groups[contents.family(item["statement"], item["name"])].append(item)
    out = []
    for (statement, name), items in groups.items():
        items.sort(key=lambda item: (not contradicts(item), -item["gap"]))
        shares = by_kind(items, size) if size else [0.0]
        agreeing = max(sum(share >= AGREES for share in shares), 1)
        out.append(dict(statement=statement, name=name, level=level(items, size), size=round(shares[0], 4), kinds=agreeing, clues=items))
    return sorted(out, key=lambda place: (-LEVELS.index(place["level"]), -place["kinds"], -place["size"]))


def contradicts(item):
    """A figure that disagrees with another print of itself. A line that was only grouped in another way does not."""
    return item["kind"] in CONTRADICTIONS and not item.get("regrouped")


def by_kind(items, size):
    """The largest gap of each kind of clue as a share of the town's size, the largest kind first.
    Kinds that judge the same figure count as one and never confirm each other."""
    largest = defaultdict(float)
    for item in items:
        kind = SAME_FIGURE.get(item["kind"], item["kind"])
        largest[kind] = max(largest[kind], item["gap"] / size)
    return sorted(largest.values(), reverse=True)


def level(items, size):
    if any(item["kind"] == "another town's page" for item in items):
        return "Very Unusual"
    if not size:
        return "Unusual"
    shares = by_kind(items, size)
    agreed = shares[1] if len(shares) > 1 else 0.0
    contradiction = max((item["gap"] for item in items if contradicts(item)), default=0.0) / size
    if agreed >= 0.05 or contradiction >= 0.2:
        return "Very Unusual"
    if contradiction >= AGREES or shares[0] >= 0.1 or agreed >= AGREES:
        return "Unusual"
    return "As Expected"


def judge(contents, reports=None, expected=None):
    """One record per report: its level and the places behind it."""
    found = collect(contents, reports, expected)
    out = []
    for report in sorted(set(contents.reports) if reports is None else reports):
        read = {place[0] for place in contents.reports.get(report, {})} & set(READABLE)
        size = contents.size(report)
        ranked = places(contents, found.get(report, []), size)
        shown = [place for place in ranked if place["level"] not in ("As Expected", "Can't Tell")]
        top = shown[0]["level"] if shown else "As Expected" if len(read) >= FEWEST_STATEMENTS else "Can't Tell"
        out.append(dict(province=report[0], town=report[1], year=report[2], level=top, revenue=size, read=sorted(read), places=shown))
    return out


def review():
    contents = Contents(figures_of())
    records = add_details(contents, expectedAmounts.Expected(contents.reports), judge(contents))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(records, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return contents, records
