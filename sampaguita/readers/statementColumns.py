import re

from openpyxl.utils.cell import coordinate_from_string

from sampaguita.core.shared import display, number, scaled, span_columns
from sampaguita.readers.statementScope import not_actual, one_fund

LINES = ("assets", "liabilities", "equity", "revenue", "expenses")
YEAR = re.compile(r"(?:[cf]y\s*)?(20\d\d)(?:\s*\(?as restated\)?)?", re.IGNORECASE)
ONE_FUND_COLUMN = re.compile(r"f\d{3}|general fund|special education fund|trust fund")
patterns = {
    "assets": r"total assets",
    "liabilities": r"total liabilities",
    "equity": r"(?:total )?(?:government equity(?: end(?:ing)?)?|net assets equity|equity)",
    "revenue": r"total (?:revenues?|income|local taxes and revenues)",
    "expenses": r"(?:(?:total )?current operating expenses|total expenses)",
}


def norm(raw):
    return re.sub(r"[^a-z0-9ñ]+", " ", re.sub(r"(?i)\(notes? *\d+\)", "", raw.lower())).strip()


def column_of(cell):
    return coordinate_from_string(cell["address"])[0]


def text(cell):
    return (cell["value"] or "").strip()


def items(sheet):
    return [row for row in sheet["rows"] if row["hidden"] == "0"]


def heading(sheet):
    return " ".join(text(cell).lower() for row in items(sheet)[:12] for cell in row["cells"] if cell["type"] != "n")


def label(row):
    return next((words for cell in row["cells"] if cell["type"] in ("s", "inlineStr", "str") and (words := norm(text(cell)))), "")


def select(row, columns):
    return [cell for cell in row["cells"] if column_of(cell) in columns and number(cell) is not None]


def span(sheet, cell):
    merged = next((mergedRange for mergedRange in sheet["merges"] if mergedRange.split(":")[0] == cell["address"]), None)
    return span_columns(merged) if merged else {column_of(cell)}


def head_of(sheet):
    return [cell for row in items(sheet)[:15] for cell in row["cells"]]


def resolve(sheet, year):
    head = head_of(sheet)
    dates = [(cell, int(match[1])) for cell in head if (match := YEAR.fullmatch(text(cell)))]
    hits = [cell for cell, dateYear in dates if dateYear == year]
    if len(hits) > 1:
        group = set().union(*(span(sheet, cell) for cell in head if text(cell).lower() in ("all funds", "consolidated")))
        funds = {column_of(cell) for cell in head if re.fullmatch(r"F\d{3}", text(cell), re.IGNORECASE)}
        combined = [cell for cell in hits if column_of(cell) in group - funds]
        if len(combined) == 1 and funds:
            return span(sheet, combined[0]), "all funds " + combined[0]["address"]
        return set(), "duplicate year"
    if hits:
        cell, columns = hits[0], span(sheet, hits[0])
        own = [other for other in head if column_of(other) in columns]
        if not_actual(norm(text(other)) for other in own):
            return set(), "column meaning conflict"
        if len(columns) == 1 and any(ONE_FUND_COLUMN.fullmatch(norm(text(other))) for other in own):
            return set(), "fund column only"
        below = coordinate_from_string(cell["address"])[1] + 1
        totals = [column_of(other) for other in own if coordinate_from_string(other["address"])[1] == below and norm(text(other)) == "total"]
        return (set(totals), "fund total " + cell["address"]) if len(totals) == 1 else (columns, cell["address"])
    isCurrent = not dates and year == int(sheet["report_year"])
    columns = single_column(sheet, head, year) if isCurrent else set()
    return columns, "single dated column" if columns else "year unresolved"


def single_column(sheet, head, year):
    title = heading(sheet)
    if not re.search(rf"december\s+31,?\s+{year}", title) or "comparative" in title:
        return set()
    notes = {column_of(cell) for cell in head if norm(text(cell)) in ("note", "notes")}
    totals = [
        row
        for row in items(sheet)
        if label(row).startswith("total ") or label(row) in ("current operating expenses", "surplus deficit for the period")
    ]
    values = [columns for row in totals if (columns := {column_of(cell) for cell in row["cells"] if number(cell) is not None} - notes)]
    isSame = len(values) >= 2 and len(values[0]) == 1 and all(value == values[0] for value in values)
    return values[0] if isSame else set()


def role(sheet):
    if sheet["kind"] != "fs_workbook":
        return "supplement"
    if sheet["state"] != "visible":
        return "hidden"
    title = norm(heading(sheet))
    if "changes in net assets" in title or "changes in equity" in title:
        return "other"
    if one_fund(title, norm(sheet.get("sheet", ""))):
        return "individual fund"
    if re.search(r"\bfinancial position\b|balance sheets?\b", title):
        return "position"
    return "performance" if re.search(r"\bfinancial performance\b|income (?:and )?expenses\b", title) else "other"


def subtotal(sheet, columns):
    rows, parts = items(sheet), []
    for name in ("total current assets", "total non current assets"):
        cells = [cell for row in rows if label(row) == name for cell in select(row, columns)]
        if len(cells) != 1:
            return []
        parts += cells
    first, second = (part["address"] for part in parts)
    if len(set(map(column_of, parts))) > 1:
        return []
    total = display(sum(map(number, parts)))
    return [
        row
        for row in rows
        if not label(row)
        for cell in select(row, {column_of(parts[0])})
        if (cell.get("formula") or "").replace("$", "") in (f"{first}+{second}", f"{second}+{first}") and display(number(cell)) == total
    ]


def aligned(sheet, grouped, columns):
    other, _ = resolve(sheet, int(sheet["report_year"]) - 1)
    if len(other) != 1 or len(columns) != 1 or other == columns:
        return set()
    amounts = []
    for group in grouped.values():
        if len(group) != 1 or select(group[0], columns) or len(select(group[0], other)) != 1:
            return set()
        extra = [cell for cell in group[0]["cells"] if column_of(cell) not in other and number(cell) is not None]
        if len(extra) != 1:
            return set()
        amounts += extra
    found = set(map(column_of, amounts))
    total, *parts = map(number, amounts)
    return found if len(found) == 1 and display(total) == display(sum(parts)) else set()


def status_of(group, cells, columns, axis, isScaled):
    if not columns:
        return axis
    if not group:
        return "missing label"
    if len(cells) > 1:
        return "multiple amounts"
    if not cells:
        isUncached = any(column_of(cell) in columns and "formula" in cell and not text(cell) for row in group for cell in row["cells"])
        return "uncached formula" if isUncached else "no amount"
    return "check units" if isScaled else "read"


def printed(cells):
    return " | ".join(f"{cell['address']}={text(cell)}" for cell in cells)


def figures(sheet, kind):
    rows, reportYear = items(sheet), int(sheet["report_year"])
    grouped = {line: [row for row in rows if re.fullmatch(patterns[line], label(row))] for line in (LINES[:3] if kind == "position" else LINES[3:])}
    if sum(map(bool, grouped.values())) < 2:
        return
    for line, prefix in (("equity", "government equity"), ("expenses", "total ")):
        if line in grouped:
            grouped[line] = [row for row in grouped[line] if label(row).startswith(prefix)] or grouped[line]
    isScaled = scaled(heading(sheet))
    headers = printed(cell for cell in head_of(sheet) if YEAR.fullmatch(text(cell)))
    for period, year in (("C", reportYear), ("B", reportYear - 1)):
        columns, axis = resolve(sheet, year)
        if period == "C" and kind == "position" and (alternate := aligned(sheet, grouped, columns)):
            columns, axis = alternate, f"{axis} shifted to {next(iter(alternate))} balanced"
        for line, group in grouped.items():
            isSubtotal = line == "assets" and not group and bool(columns)
            group = subtotal(sheet, columns) if isSubtotal else group
            cells = [cell for row in group for cell in select(row, columns)]
            status = status_of(group, cells, columns, axis, isScaled)
            cell = cells[0] if status == "read" else {}
            yield (
                (sheet["sha256"], line, period),
                dict(
                    sheet=sheet["sheet"],
                    headers=headers,
                    unit="scale unresolved" if isScaled else "PHP assumed",
                    candidates=printed(cell for row in group for cell in row["cells"] if number(cell) is not None),
                    evidence="subtotal formula" if isSubtotal else "label",
                    axis=axis,
                    labels=" | ".join(map(label, group)),
                    cell=cell.get("address", ""),
                    raw=cell.get("value", ""),
                    formula=cell.get("formula", ""),
                    value=display(number(cell)) if cell else "",
                    status=status,
                ),
            )
