import re
from collections import Counter, defaultdict
from itertools import combinations

from openpyxl.utils import column_index_from_string, get_column_letter, range_boundaries

from sampaguita.core.policy import load_policy
from sampaguita.core.shared import display, number

PESO = int(load_policy().tolerances["summaryPesos"] * 100)
THOUSAND = 100_000
PAIR = 2
FEWEST_ROWS = 5
FEWEST_COLUMNS = 3
MANY_COLUMNS = 5
MOSTLY = 0.9
MOST_COLUMNS = 16
LONGEST_SUM = 6
FARTHEST_ROW = 150
MOST_ODD_ROWS = 2
FARTHEST_NOTE = 9
LONGEST_HEADING = 40
YEARS = range(199_000, 210_000, 100)
TOTAL = re.compile(r"^\W*(?:grand |sub[ -]?|over-?all )?total", re.IGNORECASE)
RESULT = re.compile(r"\b(?:surplus|deficit|net (?!assets|property)|excess)", re.IGNORECASE)
REFERENCE = re.compile(r"(?<![A-Z!'\]])\$?([A-Z]{1,2})\$?(\d+)(?::\$?([A-Z]{1,2})\$?(\d+))?(?![\d(])")
ONLY_SUMS = re.compile(r"[=+\s()$:,A-Z\d]*")
LEFT_OUT = "left out"
TWICE = "counted twice"
FULL = "nothing subtracted"
ADDED = "added instead of subtracted"
ZERO = "printed as zero"
SWAPPED = "two digits swapped"
OTHER_ROWS = "columns add different rows"
SAME_AMOUNT = "same amount elsewhere"
NEXT_LINE = "goes on in the next line"
SUBTRACTED = "subtracted on purpose"
SUBTOTAL = "already a subtotal"
UNKNOWN = "no cause found"
PROVEN = (LEFT_OUT, TWICE, FULL, ADDED, ZERO, SWAPPED, OTHER_ROWS, SAME_AMOUNT)


class Table:
    def __init__(self, sheet):
        self.name = sheet["sheet"]
        self.amounts, self.formulas, self.labels, self.hidden = defaultdict(dict), {}, {}, set()
        self.every, self.texts, self.headed = defaultdict(dict), defaultdict(dict), set()
        for merge in sheet.get("merges", ()):
            first, _, last, _ = range_boundaries(merge)
            self.headed |= set(range(first, last + 1)) if last > first else set()
        for row in sheet["rows"]:
            self.add(int(row["row"]), row["cells"], row.get("hidden", "0") != "0")
        filled = sorted(self.amounts, key=lambda column: -sum(map(bool, self.amounts[column].values())))
        self.columns = sorted(filled[:MOST_COLUMNS])
        self.rows = sorted({row for column in self.columns for row in self.amounts[column]})

    def add(self, place, cells, isHidden):
        words, found = [], {}
        for cell in cells:
            column = column_index_from_string(re.match(r"[A-Z]+", cell["address"])[0])
            value = number(cell) if cell["type"] == "n" else None
            if value is not None:
                found[column] = round(display(value) * 100), cell.get("formula")
                self.every[column][place] = found[column][0]
                self.headed |= {column} if found[column][0] in YEARS else set()
            elif cell["type"] not in ("n", "e") and re.search(r"[^\W\d]", cell["value"] or ""):
                words.append(" ".join(cell["value"].split()))
                if len(words[-1]) > PAIR:
                    self.headed.add(column)
                    self.texts[column][place] = words[-1]
        label = next((text for text in words if len(text) > PAIR), words[0] if words else "")
        if label:
            self.labels[place] = label
        filled = [amount for amount, _ in found.values() if amount]
        if (filled and all(amount in YEARS for amount in filled)) or (not label and len(filled) < PAIR):
            return
        if isHidden:
            self.hidden.add(place)
        for column, (amount, formula) in found.items():
            self.amounts[column][place] = amount
            if formula:
                self.formulas[column, place] = formula.upper()

    def amount(self, column, row):
        return self.amounts[column].get(row)

    def heading(self, column, row):
        above = [place for place in self.texts[column] if place < row]
        text = self.texts[column][max(above)] if above else ""
        return text if 0 < len(text) <= LONGEST_HEADING else f"Column {get_column_letter(column)}"

    def is_total(self, row):
        return row not in self.labels or bool(TOTAL.search(self.labels[row]))


def near(first, second):
    return abs(first - second) < PESO


def finding(table, kind, column, row, expected, parts, support):
    printed = table.amount(column, row)
    return dict(kind=kind, column=column, row=row, printed=printed, expected=expected, gap=printed - expected, parts=parts, support=support)


def row_rules(table):
    for first, second, rest in combinations(table.columns, 3):
        yield rest, ((first, 1), (second, -1))
        yield rest, ((second, 1), (first, -1))
    for place, column in enumerate(table.columns):
        for size in range(PAIR, LONGEST_SUM + 1):
            for group in (table.columns[max(0, place - size) : place], table.columns[place + 1 : place + 1 + size]):
                if len(group) == size and (size > PAIR or group[0] < column):
                    yield column, tuple((part, 1) for part in group)


def try_rule(table, result, terms):
    kept, proved, broken = 0, [], []
    for row, printed in table.amounts[result].items():
        amounts = [(table.amount(column, row) or 0) * sign for column, sign in terms]
        filled = sum(map(bool, amounts))
        if terms[1][1] < 0 and table.amount(terms[0][0], row) is None:
            continue
        if near(sum(amounts), printed):
            proved.append(row)
            kept += bool(printed) and filled >= PAIR
        elif filled >= PAIR:
            broken.append((row, sum(amounts)))
    return kept, proved, broken


def row_slips(table):
    proved, results, found = set(), set(), []
    for result, terms in row_rules(table):
        kept, right, broken = try_rule(table, result, terms)
        if kept < FEWEST_ROWS or kept < MOSTLY * (kept + len(broken)):
            continue
        columns = frozenset([result, *(column for column, _ in terms)])
        results |= {(row, result) for row in right if table.amount(result, row)}
        proved |= {(row, column) for row in right for column in columns if table.amount(column, row)}
        found += [finding(table, "row", result, row, expected, [(column, row, sign) for column, sign in terms if table.amount(column, row)], kept) for row, expected in broken]
    readings = defaultdict(list)
    for item in found:
        if (item["row"], item["column"]) not in proved and not other_pair_fits(table, item):
            readings[item["row"], item["column"]].append(item)
    clear = [items for items in readings.values() if all(near(item["expected"], items[0]["expected"]) for item in items)]
    return [max(items, key=lambda item: item["support"]) for items in clear], results


def other_pair_fits(table, item):
    isDifference = item["parts"][-1][2] < 0
    if not isDifference:
        return not item["printed"]
    taken, row = item["parts"][-1][0], item["row"]
    return any(
        near(table.amount(column, row) - table.amount(taken, row), item["printed"])
        for column in table.columns
        if column not in (taken, item["column"]) and table.amount(column, row)
    )


def added_rows(table, column, row):
    formula = table.formulas.get((column, row), "")
    if not ONLY_SUMS.fullmatch(formula.replace("SUM", "")):
        return None
    rows = []
    for startColumn, start, endColumn, end in REFERENCE.findall(formula):
        if column_index_from_string(startColumn) != column or (endColumn and endColumn != startColumn):
            return None
        rows += range(int(start), int(end or start) + 1)
    return tuple(rows) if rows and row not in rows else None


def printed_groups(table, row):
    above = [place for place in table.rows if row - FARTHEST_ROW <= place < row]
    for group in ([place for place in above if not table.is_total(place)], [place for place in above if table.is_total(place)], above):
        for start in range(len(group)):
            yield tuple(group[start:])


def group_sum(table, column, group):
    amounts = [table.amount(column, place) or 0 for place in group]
    return sum(amounts), sum(map(bool, amounts))


def best_group(table, row, columns, groups):
    best = None
    for group in groups:
        right, wrong = [], []
        for column in columns:
            total, filled = group_sum(table, column, group)
            if filled and near(total, table.amount(column, row)):
                right.append(column)
            elif filled >= PAIR:
                wrong.append((column, total))
        distinct = len({table.amount(column, row) for column in right})
        rank = distinct, -len(wrong), -len(group)
        if distinct and (best is None or rank > best[0]):
            best = rank, group, right, wrong
    return best


def reads_right(table, column, row, group, support):
    return any(
        near(group_sum(table, column, reading)[0], table.amount(column, row))
        for reading in printed_groups(table, row)
        if support < FEWEST_COLUMNS or (reading[0] <= group[0] and support < MANY_COLUMNS)
    )


def group_slips(table):
    summable, found, notSummed = Counter(), [], []
    summed = {place for _, place in table.formulas}
    for row in table.rows:
        isSum = (table.is_total(row) or row in summed) and not RESULT.search(table.labels.get(row, ""))
        columns = [column for column in table.columns if table.amount(column, row)] if isSum else []
        formulas = {column: rows for column in columns if (rows := added_rows(table, column, row))}
        nested = [tuple(notSummed[start:]) for start in range(len(notSummed))] if table.is_total(row) else []
        groups = dict.fromkeys([*formulas.values(), *nested, *(printed_groups(table, row) if table.is_total(row) else ())])
        best = best_group(table, row, columns, groups)
        if best is None:
            notSummed.append(row)
            continue
        (distinct, *_), group, right, wrong = best
        notSummed = [place for place in notSummed if place not in group and place < group[0]] + [row]
        summable.update(right)
        lines = max(group_sum(table, column, group)[1] for column in right)
        isSure = distinct >= PAIR and len(wrong) < len(right)
        if isSure or (lines >= PAIR and len(wrong) <= len(right)):
            for column, total in wrong:
                isLonger = set(formulas.get(column, ())) > set(group)
                if not isLonger and not reads_right(table, column, row, group, distinct):
                    found.append(finding(table, "column", column, row, total, [(column, place, 1) for place in group], distinct) | dict(isSure=isSure))
        if distinct >= FEWEST_COLUMNS:
            found += odd_formulas(table, row, group, right, formulas, distinct)
    return [item for item in found if summable[item["column"]] >= PAIR or not item.get("isSure", True)]


def odd_formulas(table, row, group, right, formulas, distinct):
    for column, own in formulas.items():
        if column in right or column not in table.columns:
            continue
        odd = [place for place in sorted(set(group) ^ set(own)) if table.amount(column, place)]
        if not odd or len(odd) > MOST_ODD_ROWS or not set(own) < set(group):
            continue
        extra = -sum(table.amount(column, place) for place in odd)
        if abs(extra) >= PESO and near(group_sum(table, column, own)[0], table.amount(column, row)) and not reads_right(table, column, row, group, distinct):
            yield finding(table, "column", column, row, table.amount(column, row) - extra, [(column, place, 1) for place in group], distinct) | dict(odd=odd)


def digits_swapped(first, second):
    one, other = str(abs(first)), str(abs(second))
    if len(one) != len(other) or one == other:
        return False
    different = [place for place in range(len(one)) if one[place] != other[place]]
    return len(different) == PAIR and different[1] == different[0] + 1 and one[different[0]] == other[different[1]] and one[different[1]] == other[different[0]]


def row_cause(table, item, parts):
    printed, row = item["printed"], item["row"]
    (whole, *_), isDifference = item["parts"][0], len(item["parts"]) == PAIR and item["parts"][1][2] < 0
    if isDifference and goes_on(table, item, whole, item["parts"][1][0]):
        return NEXT_LINE, []
    if not printed:
        return ZERO, []
    if isDifference:
        taken = item["parts"][1][0]
        if near(printed, parts[whole, row]):
            return FULL, [(whole, row)]
        if near(printed, parts[whole, row] + parts[taken, row]) or near(printed, PAIR * parts[whole, row] + parts[taken, row]):
            return ADDED, [(taken, row)]
    return None


def goes_on(table, item, whole, taken):
    total = 0
    for row in range(item["row"] + 1, item["row"] + FARTHEST_NOTE):
        if table.every[whole].get(row):
            return False
        total += table.every[taken].get(row, 0)
        if total and near(total, -item["gap"]):
            return True
    return False


def has_own_lines(table, parts, column, row):
    amount, total = table.amount(column, row), 0
    before = [place for place in table.rows if place < row and table.amount(column, place)]
    if before and (column, before[-1]) in parts and near(table.amount(column, before[-1]), amount):
        return True
    for place in table.rows:
        if row < place < row + FARTHEST_NOTE:
            total += table.amount(column, place) or 0
            if near(total, amount):
                return True
    return False


def column_cause(table, item, parts):
    for factor, name in ((-1, LEFT_OUT), (1, TWICE), (-PAIR, SUBTRACTED)):
        for place, amount in parts.items():
            if amount and near(factor * amount, item["gap"]):
                isSubtotal = near(amount, item["printed"]) or (name == LEFT_OUT and (place[1] not in table.labels or has_own_lines(table, parts, *place)))
                return (SUBTOTAL if isSubtotal else name), [place]
    return None


def cause(table, item):
    gap, parts = item["gap"], {(column, row): table.amount(column, row) or 0 for column, row, _ in item["parts"]}
    if "odd" in item:
        return OTHER_ROWS, [(item["column"], row) for row in item["odd"]]
    found = row_cause(table, item, parts) if item["kind"] == "row" else column_cause(table, item, parts)
    if found:
        return found
    if digits_swapped(item["printed"], item["expected"]):
        return SWAPPED, [(item["column"], item["row"])]
    swapped = [place for place, amount in parts.items() if digits_swapped(amount, amount + gap) or digits_swapped(amount, amount - gap)]
    if swapped:
        return SWAPPED, swapped[:1]
    if gap % THOUSAND:
        elsewhere = [
            (column, row) for column in table.columns for row, amount in table.amounts[column].items()
            if abs(amount) == abs(gap) and (column, row) not in parts and (column, row) != (item["column"], item["row"])
        ]  # fmt: skip
        if elsewhere:
            return SAME_AMOUNT, elsewhere[:PAIR]
    return UNKNOWN, []


def described(table, item):
    why, places = cause(table, item)

    def line(column, row):
        return dict(cell=f"{get_column_letter(column)}{row}", label=table.labels.get(row, ""), amount=table.amount(column, row) or 0)

    def part(column, row, sign):
        return line(column, row) | dict(sign=sign) | (dict(label=table.heading(column, row)) if item["kind"] == "row" else {})

    return dict(
        sheet=table.name, kind=item["kind"], **line(item["column"], item["row"]), expected=item["expected"], gap=item["gap"], support=item["support"],
        cause=why, places=[line(*place) for place in places], parts=[part(*term) for term in item["parts"]], row=item["row"],
    )  # fmt: skip


def slips(sheet):
    table = Table(sheet)
    found, seen = [], set()
    rowItems, proved = row_slips(table)
    columnItems = [item for item in group_slips(table) if (item["row"], item["column"]) not in proved]
    for item in sorted([*columnItems, *rowItems], key=lambda item: -item["support"]):
        place = (item["kind"], item["row"], abs(item["gap"])) if item["kind"] == "row" else (item["kind"], item["row"], item["column"])
        if place not in seen and item["row"] not in table.hidden and item["column"] in table.headed:
            seen.add(place)
            found.append(described(table, item))
    sameGap = defaultdict(list)
    for item in found:
        sameGap[abs(item["gap"])].append(item)
    for group in sameGap.values():
        first, *others = sorted(group, key=lambda item: (item["cause"] not in PROVEN, item["cause"] == SAME_AMOUNT, item["row"]))
        yield first | dict(repeated=[item["cell"] for item in others])


def book_slips(sheets):
    return [item for sheet in sheets if sheet.get("state", "visible") == "visible" for item in slips(sheet)]
