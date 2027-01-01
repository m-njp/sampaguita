"""Clues where the reports contradict themselves or each other."""

from collections import Counter, defaultdict

from sampaguita.clues import matchingFigures
from sampaguita.clues.matchingFigures import settled
from sampaguita.clues.reportContents import SMALLEST_GAP, by_sheet, clue, place_of

EXACT = 1_000_000.0
FEWEST_COPIED = 5
OTHER_TOWN_LIMIT = 2
CONFIRMED = 2
SAME_TOTAL = 0.01
BOTTOM_LINES = {
    "position": ("total assets",),
    "performance": ("surplus deficit for the period",),
    "cash": ("cash balance at the end of the year",),
    "changes": ("balance at december 31",),
}
NOT_SPENDING = ("surplus", "deficit", "revenue", "receipt", "balance", "financing", "borrowing", "income")


def pages_disagree(contents, report):
    """One clue per quantity: the pages that agree against the page that stands alone.
    A balance restated openly on one page and printed unrestated on the other is no contradiction."""
    slots = contents.reports[report]
    out = {}
    for item in matchingFigures.broken(slots, contents.habits, report[:2]):
        restated = [any(figure["restated"] for figure in slots[item[side]]) for side in ("first", "second")]
        if item["gap"] < SMALLEST_GAP or restated[0] != restated[1]:
            continue
        family = contents.family(*item["first"][:2])
        key = family, item["first"][2], item["first"][-1] == 1 and item["second"][-1] == 1
        entry = out.setdefault(key, dict(places=set(), share=0.0, gap=0.0))
        entry["places"] |= {item["first"], item["second"]}
        entry["share"] = max(entry["share"], item["share"])
        entry["gap"] = max(entry["gap"], item["gap"])
    clues = []
    for (family, _, onlyLastYear), entry in out.items():
        if onlyLastYear:
            continue
        printed = [place_of(slots[place][0]) for place in sorted(entry["places"], key=str)]
        clues.append(clue("pages disagree", report, *family, entry["gap"], printed, share=round(entry["share"], 3)))
    return clues


def copied_pages(figures):
    """Pages of two towns sharing many exact amounts. The town printing them on other pages or years owns the page,
    so the other gets the clue; else both do. A page matching several pages is reported once."""
    holders = defaultdict(lambda: defaultdict(dict))
    for figure in figures:
        size = abs(figure["amount"])
        if size >= EXACT and size % 1000 and not figure["hidden"] and not figure["aside"] and figure["statement"] != "schedule" and figure["year"] == figure["report_year"]:
            holders[round(size, 2), figure["year"]][figure["province"], figure["town"]].setdefault(figure["sheet_id"], figure)
    shared = defaultdict(list)
    for towns in holders.values():
        if len(towns) == OTHER_TOWN_LIMIT:
            first, second = (towns[town] for town in sorted(towns))
            for one in first.values():
                for other in second.values():
                    shared[one["sheet_id"], other["sheet_id"]].append((one, other))
    elsewhere = defaultdict(set)
    for figure in figures:
        if abs(figure["amount"]) >= EXACT and not figure["aside"]:
            elsewhere[figure["province"], figure["town"], round(abs(figure["amount"]), 2)].add(figure["sheet_id"])
    clues = {}
    for pairs in sorted(shared.values(), key=len):
        if len(pairs) < FEWEST_COPIED:
            continue
        pairs.sort(key=lambda pair: -abs(pair[0]["amount"]))
        confirmed = [
            sum(len(elsewhere[pair[own]["province"], pair[own]["town"], round(abs(pair[own]["amount"]), 2)] - {pair[own]["sheet_id"]}) > 0 for pair in pairs)
            for own in (0, 1)
        ]
        for own, other in ((0, 1), (1, 0)):
            if confirmed[own] >= CONFIRMED and confirmed[own] >= 3 * confirmed[other]:
                continue
            figure, twin = pairs[0][own], pairs[0][other]
            report = figure["province"], figure["town"], figure["report_year"]
            printed = [place_of(pair[position]) for pair in pairs[:3] for position in (own, other)]
            clues[figure["sheet_id"]] = clue(
                "another town's page", report, figure["statement"], figure["name"], abs(figure["amount"]), printed, count=len(pairs), other_town=twin["town"]
            )
    return list(clues.values())


def last_year_changed(contents, report):
    """Amounts for last year that differ from last year's own report, the largest first."""
    province, town, year = report
    before = contents.reports.get((province, town, year - 1))
    if not before:
        return []
    found = {}
    for place, printed in contents.reports[report].items():
        if place[-1] != 1 or place[0] in ("budget", "obligations", "trial", "schedule", "property"):
            continue
        old = before.get((*place[:-1], 0))
        now, then = settled(printed), settled(old) if old else None
        if now is None or then is None or abs(abs(now) - abs(then)) < SMALLEST_GAP or min(abs(now), abs(then)) < matchingFigures.SMALLEST:
            continue
        family = contents.family(*place[:2])
        gap = abs(abs(now) - abs(then))
        if family not in found or gap > found[family]["gap"]:
            openly = any(figure["restated"] for figure in printed)
            found[family] = clue("last year changed", report, *family, gap, [place_of(old[0]), place_of(printed[0])], restated=openly)
            found[family]["regrouped"] = total_kept(contents.reports[report], before, place)
    return sorted(found.values(), key=lambda item: -item["gap"])


def total_kept(slots, before, place):
    """True when the page's last line did not change: the money was only grouped in another way."""
    for name in BOTTOM_LINES.get(place[0], ()):
        now, old = slots.get((place[0], name, *place[2:])), before.get((place[0], name, *place[2:-1], 0))
        if name != place[1] and now and old and (one := settled(now)) and (other := settled(old)):
            return abs(one - other) <= SAME_TOTAL * abs(other)
    return False


def over_budget(figures):
    """Spending lines above the final budget, on rows whose own difference column proves how the columns were read."""
    clues = []
    for sheetFigures in by_sheet(figure for figure in figures if figure["statement"] == "budget" and not figure["hidden"]).values():
        rows = defaultdict(lambda: defaultdict(list))
        for figure in sheetFigures:
            rows[figure["row"]][figure["measure"]].append(figure)
        found = []
        for measures in rows.values():
            if len(measures["final"]) != 1 or len(measures["actual"]) != 1:
                continue
            final, actual = measures["final"][0], measures["actual"][0]
            gap = actual["amount"] - final["amount"]
            proved = any(abs(abs(difference["amount"]) - abs(gap)) <= 1 for difference in measures["difference"])
            spending = actual["element"] == "expenses" and not any(word in actual["name"] for word in NOT_SPENDING)
            if proved and spending and final["amount"] > 0 and gap >= SMALLEST_GAP and actual["year"] == actual["report_year"]:
                found.append((gap, final, actual))
        if found:
            gap, final, actual = max(found, key=lambda item: item[0])
            report = actual["province"], actual["town"], actual["report_year"]
            clues.append(clue("over the budget", report, "budget", actual["name"], gap, [place_of(final), place_of(actual)], count=len(found)))
    strongest = {}
    for item in clues:
        report = item["province"], item["town"], item["year"]
        if report not in strongest or item["gap"] > strongest[report]["gap"]:
            strongest[report] = item
    return list(strongest.values())


def kinds(clues):
    return Counter(item["kind"] for item in clues)
