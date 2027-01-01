"""Property that grew by more than the year's purchases explain.

closing = opening + purchases - non-cash expenses + everything else. The usual size of everything else comes from the
other towns.
"""

from collections import defaultdict

import numpy as np

from sampaguita.clues.matchingFigures import CLOSE, settled
from sampaguita.clues.reportContents import SMALLEST_GAP, clue, place_of

KIND = "property not explained"
PROPERTY = "property plant and equipment"
HELD = ("position", PROPERTY, "all", "amount")
WRITTEN_OFF = ("performance", "non cash expenses", "all", "amount", 0)
RARE = 0.1
FEWEST_CHANGES = 60


def added_up(lines):
    """The sum of the lines. A line equal to all the others together is their subtotal and counts once."""
    amounts = [abs(line["amount"]) for line in lines]
    return max(amounts) if len(amounts) > 1 and abs(2 * max(amounts) - sum(amounts)) <= CLOSE else sum(amounts)


def purchases(slots):
    """The purchase lines of property on one cash flow page; empty when a line is printed with two amounts,
    or when two pages add up differently."""
    pages = defaultdict(lambda: defaultdict(list))
    for place, printed in slots.items():
        if place[0] == "cash" and place[2:] == ("all", "amount", 0) and place[1].startswith(("purchase", "acquisition")) and PROPERTY in place[1]:
            for figure in printed:
                pages[figure["sheet_id"]][place[1]].append(figure)
    if any(settled(printed) is None for lines in pages.values() for printed in lines.values()):
        return []
    found = [[printed[0] for printed in lines.values()] for lines in pages.values()]
    sums = [added_up(lines) for lines in found]
    return found[0] if found and max(sums) - min(sums) <= CLOSE else []


def unexplained(byReport, report):
    """(share of the opening balance, amount, printed figures) that purchases do not explain, or None."""
    slots = byReport[report]
    closing, bought, lost = slots.get((*HELD, 0)), purchases(slots), slots.get(WRITTEN_OFF)
    if not closing or not bought or not lost or settled(closing) is None or settled(lost) is None:
        return None
    older = byReport.get((*report[:2], report[2] - 1), {})
    found = []
    for opening in (slots.get((*HELD, 1)), older.get((*HELD, 0))):
        start = settled(opening) if opening else None
        if start and start > 0:
            rest = settled(closing) - start - added_up(bought) + abs(settled(lost))
            found.append((rest / start, rest, (opening[0], *bought, lost[0], closing[0])))
    return min(found, key=lambda item: abs(item[0])) if found else None


def shares(byReport):
    return {report: found[0] for report in list(byReport) if (found := unexplained(byReport, report))}


def property_not_explained(contents, usual, report):
    """usual is shares() of the untouched reports; the town that is judged is left out of it."""
    found = unexplained(contents.reports, report)
    others = np.array([share for other, share in usual.items() if other[:2] != report[:2]])
    if not found or len(others) < FEWEST_CHANGES:
        return []
    share, rest, printed = found
    rarity = float((1 + np.sum(others >= share)) / (1 + len(others)))
    if rest < SMALLEST_GAP or rarity > RARE:
        return []
    family = contents.family(*HELD[:2])
    return [clue(KIND, report, *family, rest, [place_of(figure) for figure in printed], rarity=round(rarity, 4), compared=len(others))]
