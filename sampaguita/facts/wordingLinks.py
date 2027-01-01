from collections import Counter, defaultdict

SMALLEST = 1000.0
FEWEST_TOWNS = 3
FEWEST_WITHOUT_SHARED_WORD = 6
SIDE_BY_SIDE = 0.02


def line_of(figure):
    return figure["statement"], figure["line"]


def printings(figures):
    out = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    for figure in figures:
        if figure["year"] and not figure["repeated"] and not figure["hidden"] and not figure["aside"] and abs(figure["amount"]) >= SMALLEST:
            place = figure["town"], figure["province"], figure["statement"], figure["fund"], figure["measure"], figure["year"]
            out[place][figure["sheet_id"]][round(figure["amount"], 2)].add(figure["line"])
    return out


def links(figures):
    towns = defaultdict(set)
    for place, sheets in printings(figures).items():
        singles = [{amount: next(iter(lines)) for amount, lines in amounts.items() if len(lines) == 1} for amounts in sheets.values()]
        for position, first in enumerate(singles):
            for second in singles[position + 1 :]:
                shared = first.keys() & second.keys()
                for amount in shared:
                    if first[amount] != second[amount]:
                        pair = tuple(sorted((first[amount], second[amount])))
                        towns[place[2], *pair].add(place[:2])
    return {pair: places for pair, places in towns.items() if len(places) >= needed(pair)}


def needed(pair):
    _, first, second = pair
    return FEWEST_TOWNS if set(first.split()) & set(second.split()) else FEWEST_WITHOUT_SHARED_WORD


def side_by_side(figures, pairs):
    sheets = defaultdict(set)
    for figure in figures:
        sheets[line_of(figure)].add(figure["sheet_id"])
    return {
        (statement, first, second): len(sheets[statement, first] & sheets[statement, second])
        / min(len(sheets[statement, first]), len(sheets[statement, second]))
        for statement, first, second in pairs
    }


def join(figures):
    pairs = links(figures)
    together = side_by_side(figures, pairs)
    frequency = Counter(line_of(figure) for figure in figures)
    sheets = defaultdict(set)
    for figure in figures:
        sheets[line_of(figure)].add(figure["sheet_id"])
    groups = {}
    for statement, first, second in sorted(pairs, key=lambda pair: (-len(pairs[pair]), pair)):
        if together[statement, first, second] > SIDE_BY_SIDE:
            continue
        one = groups.get((statement, first), {first})
        other = groups.get((statement, second), {second})
        if one is other or apart(sheets, statement, one, other):
            continue
        merged = one | other
        for label in merged:
            groups[statement, label] = merged
    return {
        (statement, label): max(group, key=lambda name: (frequency[statement, name], name)) for (statement, label), group in groups.items()
    }


def apart(sheets, statement, one, other):
    onePlaces = set().union(*(sheets[statement, label] for label in one))
    otherPlaces = set().union(*(sheets[statement, label] for label in other))
    return len(onePlaces & otherPlaces) > SIDE_BY_SIDE * min(len(onePlaces), len(otherPlaces))
