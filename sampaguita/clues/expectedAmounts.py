"""What a line should be about, from last year's figure and how the same line grew in the other towns.

The range holds the changes of four in five other town-years. Nothing is assumed about a town that the others do not show.
"""

import math
from collections import defaultdict

import numpy as np

from sampaguita.clues import propertyFlow
from sampaguita.clues.matchingFigures import settled
from sampaguita.clues.reportContents import SMALLEST_GAP, clue, place_of

STATEMENTS = ("position", "performance", "cash")
FLOWS = ("performance", "cash")
FEWEST_THIS_YEAR = 8
FEWEST_CHANGES = 30
USUAL = 0.8
NARROWEST = 0.03
RARE = 0.02
UNCOMMON = 0.1
OUTSIDE = 1.5
SIMILAR = 0.15
FEWEST_REPEATED = 5
REPEATED_SHARE = 0.5


def changes(byReport):
    """(statement, line, fund) to the yearly change of every report that prints both years, as a log ratio."""
    out = defaultdict(dict)
    for report, slots in byReport.items():
        for place, printed in slots.items():
            if place[-1] or place[0] not in STATEMENTS or place[3] != "amount":
                continue
            now, before = settled(printed), settled(slots.get((*place[:-1], 1)) or printed[:0] or [dict(amount=0.0)])
            if now and before and now > 0 and before > 0:
                out[place[:3]][report] = math.log(now / before)
    return {line: found for line, found in out.items() if len(found) >= FEWEST_CHANGES}


class Expected:
    """The usual change of a line, always without the town that is judged."""

    def __init__(self, byReport):
        self.changes = changes(byReport)
        self.unexplained = propertyFlow.shares(byReport)
        self.cache = {}

    def usual(self, line, report):
        """(usual change in that year, half width of the usual range, all misses of the others in order), or None."""
        key = line, report[:2]
        if key not in self.cache:
            self.cache[key] = self._others(*key)
        centres, width, misses = self.cache[key]
        return (centres[report[2]], width, misses) if report[2] in centres else None

    def _others(self, line, town):
        """(usual change by year, half width of the usual range, sorted misses) of every town but this one."""
        others = {other: change for other, change in self.changes.get(line, {}).items() if other[:2] != town}
        byYear = defaultdict(list)
        for other, change in others.items():
            byYear[other[2]].append(change)
        centres = {year: float(np.median(found)) for year, found in byYear.items() if len(found) >= FEWEST_THIS_YEAR}
        if len(others) < FEWEST_CHANGES or not centres:
            return {}, NARROWEST, []
        misses = np.sort([abs(change - centres[other[2]]) for other, change in others.items() if other[2] in centres])
        return centres, max(float(np.quantile(misses, USUAL)), NARROWEST), misses

    def judge(self, line, report, now, before):
        """How far a figure is from its expected amount and how rarely others miss by as much; None when it cannot be judged."""
        usual = self.usual(line, report)
        if not usual or not now or not before or now <= 0 or before <= 0:
            return None
        centre, width, misses = usual
        miss = math.log(now / before) - centre
        return dict(
            distance=miss / width,
            rarity=float((1 + len(misses) - np.searchsorted(misses, abs(miss))) / (len(misses) + 1)),
            compared=len(misses),
            expected=before * math.exp(centre),
            low=before * math.exp(centre - width),
            high=before * math.exp(centre + width),
        )


def judged(contents, expected, report):
    """Each judgeable line with its two figures. Where this and last year's report differ on last year, the figure
    making this year more usual is used, so a wrong old figure is not counted again."""
    slots = contents.reports[report]
    older = contents.reports.get((*report[:2], report[2] - 1), {})
    for place, printed in slots.items():
        if place[-1] or place[0] not in STATEMENTS or place[3] != "amount":
            continue
        now = settled(printed)
        found = []
        for last in (slots.get((*place[:-1], 1)), older.get(place)):
            before = settled(last) if last else None
            if verdict := expected.judge(place[:3], report, now, before):
                found.append((place, now, before, printed[0], last[0], verdict))
        if found:
            yield min(found, key=lambda item: abs(item[-1]["distance"]))


def far_from_expected(contents, expected, report):
    found = {}
    for place, now, _, current, last, verdict in judged(contents, expected, report):
        gap = abs(now - verdict["expected"])
        if verdict["rarity"] > RARE or abs(verdict["distance"]) < OUTSIDE or gap < SMALLEST_GAP:
            continue
        family = contents.family(*place[:2])
        if family not in found or gap > found[family]["gap"]:
            ranges = {name: round(verdict[name], 2) for name in ("expected", "low", "high")}
            ranges |= dict(rarity=round(verdict["rarity"], 4), compared=verdict["compared"])
            found[family] = clue("far from expected", report, *family, gap, [place_of(last), place_of(current)], **ranges)
    return sorted(found.values(), key=lambda item: -item["gap"])


def money_moved(contents, expected, report):
    """The pair whose surprises cancel best: one too low, one too high, by a similar sum. Both stand under one
    heading, such as expenses; revenue and expenses that miss by similar sums are chance."""
    groups = defaultdict(list)
    for place, now, _, current, _, verdict in judged(contents, expected, report):
        if verdict["rarity"] <= UNCOMMON and abs(now - verdict["expected"]) >= SMALLEST_GAP and current["element"]:
            groups[place[0], place[2], current["element"]].append((now - verdict["expected"], place, current, verdict))
    best = None
    for (statement, _, _), lines in groups.items():
        for shortfall, lowPlace, lowFigure, lowVerdict in lines:
            for excess, highPlace, highFigure, highVerdict in lines:
                if shortfall < 0 < excess and abs(excess + shortfall) <= SIMILAR * max(excess, -shortfall):
                    if contents.family(*lowPlace[:2]) == contents.family(*highPlace[:2]) or statement == "cash":
                        continue
                    gap = min(excess, -shortfall)
                    if best is None or gap > best["gap"]:
                        best = clue(
                            "money moved",
                            report,
                            statement,
                            highPlace[1],
                            gap,
                            [place_of(lowFigure), place_of(highFigure)],
                            other_name=lowPlace[1],
                            expected=[round(lowVerdict["expected"], 2), round(highVerdict["expected"], 2)],
                        )
    return [best] if best else []


def repeated_page(contents, report):
    """A page of yearly flows that prints last year's amounts again."""
    same, seen = defaultdict(list), defaultdict(int)
    slots = contents.reports[report]
    for place, printed in slots.items():
        last = slots.get((*place[:-1], 1))
        if place[-1] or place[0] not in FLOWS or not last:
            continue
        now, before = settled(printed), settled(last)
        if now and before and abs(now) >= 1000 and now % 1000:
            seen[place[0], place[2]] += 1
            if now == before:
                same[place[0], place[2]].append((printed[0], last[0]))
    out = []
    for page, figures in same.items():
        if len(figures) >= FEWEST_REPEATED and len(figures) >= REPEATED_SHARE * seen[page]:
            current, last = max(figures, key=lambda pair: abs(pair[0]["amount"]))
            out.append(clue("repeated page", report, page[0], current["name"], abs(current["amount"]), [place_of(last), place_of(current)], count=len(figures)))
    return out
