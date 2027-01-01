"""Figures that should be the same wherever a report prints them, learned from the other towns.

No list says which lines must agree. Two lines on different statements belong together when nearly every report that
prints both prints the same amount. A report that breaks such a habit gets a clue, and the habit is always measured
without the town in question.
"""

from collections import Counter, defaultdict

from sampaguita.facts.figureStore import NOT_STATED

SMALLEST = 1000.0
CLOSE = 1.0
FEWEST_REPORTS = 25
FEWEST_TOWNS = 8
HABIT = 0.85
MOST_LINES_PER_AMOUNT = 12


def slot(figure):
    """What a figure is, independent of the town: statement, line, fund, meaning and this year or the one before."""
    age = figure["report_year"] - figure["year"] if figure["year"] else None
    return figure["statement"], figure["name"], figure["fund"], figure["measure"], age


def reports(figures):
    """(province, town, report year) to every slot, with the amounts printed for it and where."""
    out = defaultdict(lambda: defaultdict(list))
    for figure in figures:
        if figure["hidden"] or figure["repeated"] or figure["aside"] or figure["fund"] == NOT_STATED:
            continue
        if figure["measure"] in ("difference", "balance"):
            continue
        place = slot(figure)
        if place[-1] in (0, 1):
            out[figure["province"], figure["town"], figure["report_year"]][place].append(figure)
    return out


def settled(printed):
    """The amount of a slot when every sheet that prints it agrees; otherwise None."""
    amounts = [figure["amount"] for figure in printed]
    return amounts[0] if max(amounts) - min(amounts) <= CLOSE else None


def comparable(first, second):
    """Pairs across statements, or across funds of one statement never: a fund is not the whole town."""
    return first[0] != second[0] and first[2] == second[2]


def habits(byReport):
    """Pairs of slots that agree in nearly every report: pair to its agreeing and all reports, by town."""
    together = Counter()
    for slots in byReport.values():
        byAmount = defaultdict(list)
        for place, printed in slots.items():
            amount = settled(printed)
            if amount is not None and abs(amount) >= SMALLEST:
                byAmount[round(abs(amount))].append(place)
        for places in byAmount.values():
            if 2 <= len(places) <= MOST_LINES_PER_AMOUNT:
                places = sorted(places, key=str)
                together.update(
                    (first, second) for position, first in enumerate(places) for second in places[position + 1 :] if comparable(first, second)
                )
    wanted = {pair for pair, count in together.items() if count >= FEWEST_REPORTS}
    partners = defaultdict(set)
    for first, second in wanted:
        partners[first].add(second)
    out = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for (province, town, _), slots in byReport.items():
        for first in slots.keys() & partners.keys():
            for second in partners[first] & slots.keys():
                one, other = settled(slots[first]), settled(slots[second])
                if one is None or other is None or max(abs(one), abs(other)) < SMALLEST:
                    continue
                count = out[first, second][province, town]
                count[0] += abs(abs(one) - abs(other)) <= max(CLOSE, 0.0001 * abs(one))
                count[1] += 1
    return {pair: dict(towns) for pair, towns in out.items() if strong(towns)}


def strong(towns, without=None):
    kept = [count for town, count in towns.items() if town != without]
    seen = sum(count[1] for count in kept)
    return len(kept) >= FEWEST_TOWNS and seen >= FEWEST_REPORTS and sum(count[0] for count in kept) >= HABIT * seen


def broken(slots, known, town):
    """Habits this report breaks, each with the share of other reports that keep it."""
    out = []
    for (first, second), towns in known.items():
        if first not in slots or second not in slots or not strong(towns, town):
            continue
        one, other = settled(slots[first]), settled(slots[second])
        if one is None or other is None or max(abs(one), abs(other)) < SMALLEST:
            continue
        gap = abs(abs(one) - abs(other))
        if gap > max(CLOSE, 0.0001 * max(abs(one), abs(other))):
            kept = [count for place, count in towns.items() if place != town]
            out.append(
                dict(first=first, second=second, amounts=(one, other), gap=gap, share=sum(count[0] for count in kept) / sum(count[1] for count in kept))
            )
    return out


FEWEST_BRIDGES = 3
BRIDGE_SHARE = 0.6
SIDE_BY_SIDE = 0.02


def bridges(byReport, known):
    """Labels of one statement that different towns use for the line a matching figure (e.g. cash flow) agrees
    with. Labels printed side by side on one sheet are never joined."""
    present, matched = defaultdict(Counter), defaultdict(set)
    beside, reportsOf = Counter(), Counter()
    for (province, town, _), slots in byReport.items():
        amounts = {place: amount for place, printed in slots.items() if (amount := settled(printed)) is not None and abs(amount) >= SMALLEST}
        reportsOf.update(amounts.keys())
        for pair in known:
            for wanted, partner in (pair, pair[::-1]):
                if partner not in amounts:
                    continue
                family = (wanted[0], *wanted[2:])
                for place, amount in amounts.items():
                    if place == wanted or (place[0], *place[2:]) != family:
                        continue
                    beside[wanted, place] += wanted in amounts and abs(amounts[wanted] - amount) > CLOSE
                    if wanted not in amounts:
                        present[wanted][place] += 1
                        if abs(abs(amount) - abs(amounts[partner])) <= CLOSE:
                            matched[wanted, place].add((province, town))
    out = {}
    for (wanted, place), towns in sorted(matched.items(), key=lambda entry: (-len(entry[1]), str(entry[0]))):
        rare = min(reportsOf[wanted], reportsOf[place])
        if len(towns) >= FEWEST_BRIDGES and beside[wanted, place] <= SIDE_BY_SIDE * rare and len(towns) >= BRIDGE_SHARE * present[wanted][place] / 3:
            out.setdefault((place[0], place[1]), wanted[1])
    return {label: name for label, name in out.items() if (label[0], name) not in out}
