import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from itertools import pairwise

from .staticRollup import place_of

TITLE = re.compile(r"\b(?:balance sheets?|financial (?:position|condition|performance))\b")
YEAR = re.compile(r"(?:[cf]y\s*|december 31,?\s+)?(20\d\d)(?:\s*\(?(?:as )?restated\)?)?")
DATE = re.compile(r"(?:as (?:at|of)|end(?:ed|ing)) december 31,?\s+(20\d\d)\b")
SCALED = re.compile(r"\b(?:in|pesos?|php) (?:thousands?|millions?|billions?)\b")
FUNDS = {
    "GF": re.compile(r"\b(?:gen(?:eral)?\.? fund|gf)\b"),
    "SEF": re.compile(r"\b(?:special education fund|sef)\b"),
    "TF": re.compile(r"\b(?:trust fund|tf)\b"),
}
CONSOLIDATED = "CONSOLIDATED"
HEAD_ROWS = 8


def text(cell):
    return " ".join(str(cell.get("value") or "").lower().split())


def label(row):
    return " ".join(text(cell) for cell in row["cells"] if cell["type"] in ("s", "str", "inlineStr"))


def index(cell):
    return place_of(cell["address"])


def currency_pair(years, rows):
    if len(years) != 2 or any(len(columns) != 1 for columns, _ in years):
        return False
    columns = set().union(*(columns for columns, _ in years))
    matches = 0
    for row in rows:
        markers = {index(cell) for cell in row["cells"] if text(cell) in ("₱", "p", "php")}
        numeric = {index(cell) for cell in row["cells"] if cell["type"] == "n"}
        if numeric & columns:
            return False
        matches += columns <= markers and {column + 1 for column in columns} <= numeric
    return matches >= 2


def fund_names(name):
    return [CONSOLIDATED] if name in ("consolidated", "all funds", "total") else [fund for fund, pattern in FUNDS.items() if pattern.fullmatch(name)]


def header_columns(sheet, head, body):
    year, years, group = int(sheet["report_year"]), [], []
    merges = dict(mergedRange.split(":") for mergedRange in sheet.get("merges", []))

    def span(cell):
        return set(range(index(cell), place_of(merges.get(cell["address"], cell["address"])) + 1))

    for row in head:
        years += [(span(cell), int(match[1])) for cell in row["cells"] if (match := YEAR.fullmatch(text(cell)))]
        headers = [(fund, span(cell)) for cell in row["cells"] for fund in fund_names(text(cell))]
        group += headers if len(headers) > 1 else []

    heading = " ".join(map(label, head))
    dates = DATE.findall(heading)
    isHeld = SCALED.search(heading) or any(int(date) != year for date in dates)
    current = [columns for columns, printed in years if printed == year]
    if group:
        matches = defaultdict(list)
        for fund, columns in group:
            matches[fund] += [columns & section for section in current if columns & section]
        return {fund: found[0] if len(found) == 1 and not isHeld else set() for fund, found in matches.items()}

    funds = [fund for fund, pattern in FUNDS.items() if pattern.search(heading)]
    if not funds and re.search(r"\b(?:consolidated|all funds)\b", heading):
        funds = [CONSOLIDATED]
    if len(funds) != 1:
        return {}
    if dates and not isHeld and "comparative" not in heading and (not years or len(current) == len(years) == 1):
        return {funds[0]: None}
    columns = current[0] if len(current) == 1 and not isHeld else set()
    return {funds[0]: {column + 1 for column in columns} if columns and currency_pair(years, body) else columns}


def amount_cell(row, columns):
    if columns == set():
        return {}, "HELD_SCOPE"
    cells = [cell for cell in row["cells"] if columns is None or index(cell) in columns]
    numeric = [cell for cell in cells if cell["type"] == "n"]
    if len(numeric) > 1:
        return {}, "AMBIGUOUS"
    if not numeric:
        return (cells[0], "NON_NUMERIC") if len(cells) == 1 else ({}, "BLANK")
    cell = numeric[0]
    if cell.get("value") in (None, ""):
        return cell, "UNCACHED" if "formula" in cell else "BLANK"
    try:
        return cell, "READ" if Decimal(str(cell["value"])).is_finite() else "NON_NUMERIC"
    except InvalidOperation:
        return cell, "NON_NUMERIC"


def readings(sheets, identify):
    groups = defaultdict(list)
    for sheet in sheets:
        if sheet["state"] != "visible":
            continue
        rows = [row for row in sheet["rows"] if row.get("hidden", "0") not in ("1", "true")]
        titles = [(place, match[0]) for place, row in enumerate(rows) if (match := TITLE.search(label(row)))]
        for (start, title), (end, _) in pairwise([*titles, (len(rows), "")]):
            named = [(place, role) for place in range(start, end) if (role := identify(title, label(rows[place])))]
            if not named:
                continue
            split = min(named[0][0], start + HEAD_ROWS)
            scope = header_columns(sheet, rows[max(0, start - 1) : split], rows[split:end])
            for place, role in named:
                for fund, columns in scope.items():
                    cell, state = amount_cell(rows[place], columns)
                    groups[sheet["town"], int(sheet["report_year"])].append(
                        {name: sheet[name] for name in ("file", "sha256", "sheet")}
                        | dict(fund=fund, role=role, row=rows[place]["row"], label=label(rows[place]), cell=cell.get("address"))
                        | dict(raw=cell.get("value"), formula=cell.get("formula"), state=state)
                    )
    return groups


def resolve(evidence, fund, role):
    sources = [item for item in evidence if item["fund"] == fund and item["role"] == role]
    values = {Decimal(str(item["raw"])) for item in sources if item["state"] == "READ"}
    if len(values) > 1:
        return None, "CONFLICT"
    if values:
        return values.pop(), "READ"
    return None, "/".join(sorted({source["state"] for source in sources})) or "MISSING"
