"""Read visible, current-year statement amounts without substituting a comparative or a blank."""

import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation

TITLE = re.compile(r"\b(?:balance sheets?|financial (?:position|condition|performance))\b")
YEAR = re.compile(r"(?:[cf]y\s*|december 31,?\s+)?(20\d\d)(?:\s*\(?(?:as )?restated\)?)?")
FUNDS = {
    "GF": re.compile(r"\b(?:gen(?:eral)?\.? fund|gf)\b"),
    "SEF": re.compile(r"\b(?:special education fund|sef)\b"),
    "TF": re.compile(r"\b(?:trust fund|tf)\b"),
}
CONSOLIDATED = "CONSOLIDATED"


def text(cell):
    return " ".join(str(cell.get("value") or "").lower().split())


def label(row):
    return " ".join(text(cell) for cell in row["cells"] if cell["type"] in ("s", "str", "inlineStr"))


def column(address):
    return re.match("[A-Z]+", address)[0]


def index(address):
    result = 0
    for letter in column(address):
        result = 26 * result + ord(letter) - 64
    return result


def currency_pair(years, rows):
    if len(years) != 2 or any(len(cols) != 1 for cols, _ in years):
        return False
    columns = {next(iter(cols)) for cols, _ in years}
    matches = 0
    for row in rows:
        markers = {index(cell["address"]) for cell in row["cells"] if text(cell) in ("₱", "p", "php")}
        numeric = {index(cell["address"]) for cell in row["cells"] if cell["type"] == "n"}
        if numeric & columns:
            return False
        if columns <= markers and {column + 1 for column in columns} <= numeric:
            matches += 1
    return matches >= 2


def header_columns(sheet, head, body):
    year = int(sheet["report_year"])
    merges = {mergedRange.split(":")[0]: mergedRange.split(":")[-1] for mergedRange in sheet.get("merges", [])}

    def span(cell):
        first = cell["address"]
        return set(range(index(first), index(merges.get(first, first)) + 1))

    years, group = [], []
    for row in head:
        headers = []
        for cell in row["cells"]:
            name = text(cell)
            if match := YEAR.fullmatch(name):
                years.append((span(cell), int(match[1])))
            elif name in ("consolidated", "all funds", "total"):
                headers.append((CONSOLIDATED, span(cell)))
            else:
                for fund, pattern in FUNDS.items():
                    if pattern.fullmatch(name):
                        headers.append((fund, span(cell)))
        if len(headers) > 1:
            group.extend(headers)

    heading = " ".join(label(headRow) for headRow in head)
    scaled = re.search(r"\b(?:in|pesos?|php) (?:thousands?|millions?|billions?)\b", heading)
    dates = re.findall(r"(?:as (?:at|of)|end(?:ed|ing)) december 31,?\s+(20\d\d)\b", heading)
    held = scaled or any(int(date) != year for date in dates)
    current = [cols for cols, printed in years if printed == year]
    if group:
        result = defaultdict(list)
        for fund, cols in group:
            result[fund].extend(cols & section for section in current if cols & section)
        return {
            fund: matches[0] if len(matches) == 1 and not held else set() for fund, matches in result.items()
        }

    funds = [fund for fund, pattern in FUNDS.items() if pattern.search(heading)]
    if not funds and re.search(r"\b(?:consolidated|all funds)\b", heading):
        funds = [CONSOLIDATED]
    if len(funds) != 1:
        return {}
    columns = current[0] if len(current) == 1 and not held else set()
    if columns and currency_pair(years, body):
        columns = {column + 1 for column in columns}
    if (
        (not years or len(current) == len(years) == 1)
        and dates
        and not held
        and "comparative" not in heading
    ):
        columns = None
    return {funds[0]: columns}


def amount_cell(row, columns):
    if columns == set():
        return {}, "HELD_SCOPE"
    cells = [cell for cell in row["cells"] if columns is None or index(cell["address"]) in columns]
    numeric = [cell for cell in cells if cell["type"] == "n"]
    if len(numeric) > 1:
        return {}, "AMBIGUOUS"
    if not numeric:
        if len(cells) == 1:
            return cells[0], "NON_NUMERIC"
        return {}, "BLANK"
    cell = numeric[0]
    if cell.get("value") in (None, ""):
        return cell, "UNCACHED" if "formula" in cell else "BLANK"
    try:
        if Decimal(str(cell["value"])).is_finite():
            return cell, "READ"
    except InvalidOperation:
        pass
    return cell, "NON_NUMERIC"


def readings(sheets, identify):
    groups = defaultdict(list)
    for sheet in sheets:
        if sheet["state"] != "visible":
            continue
        rows = [row for row in sheet["rows"] if row.get("hidden", "0") not in ("1", "true")]
        titles = [(rowPosition, match[0]) for rowPosition, row in enumerate(rows) if (match := TITLE.search(label(row)))]
        for titlePosition, (start, title) in enumerate(titles):
            end = titles[titlePosition + 1][0] if titlePosition + 1 < len(titles) else len(rows)
            scope = None
            for rowPosition in range(start, end):
                row = rows[rowPosition]
                line = label(row)
                role = identify(title, line)
                if not role:
                    continue
                if scope is None:
                    split = min(rowPosition, start + 8)
                    head = rows[max(0, start - 1) : split]
                    scope = header_columns(sheet, head, rows[split:end])
                for fund, columns in scope.items():
                    cell, state = amount_cell(row, columns)
                    groups[sheet["town"], int(sheet["report_year"])].append(
                        {
                            "file": sheet["file"],
                            "sha256": sheet["sha256"],
                            "sheet": sheet["sheet"],
                            "fund": fund,
                            "role": role,
                            "row": row["row"],
                            "label": line,
                            "cell": cell.get("address"),
                            "raw": cell.get("value"),
                            "formula": cell.get("formula"),
                            "state": state,
                        }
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
