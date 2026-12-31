"""Conservative column resolver for the five financial highlights."""

import re
from collections import defaultdict

from openpyxl.utils.cell import coordinate_from_string

from sampaguita.core.shared import DATA, display, number, read, save, scaled, span_columns, tabs
from sampaguita.readers.statementScope import not_actual, one_fund

LINES = ("assets", "liabilities", "equity", "revenue", "expenses")


def norm(raw):
    return re.sub(r"[^a-z0-9ñ]+", " ", re.sub(r"(?i)\(notes? *\d+\)", "", raw.lower())).strip()


YEAR = re.compile(r"(?:[cf]y\s*)?(20\d\d)(?:\s*\(?as restated\)?)?", re.IGNORECASE)


def column_of(cell):
    return coordinate_from_string(cell["address"])[0]


def text(cell):
    return (cell["value"] or "").strip()


def items(sheet):
    return [row for row in sheet["rows"] if row["hidden"] == "0"]


def heading(sheet):
    return " ".join(
        text(cell).lower() for row in items(sheet)[:12] for cell in row["cells"] if cell["type"] != "n"
    )


def label(row):
    return next(
        (
            norm(text(cell))
            for cell in row["cells"]
            if cell["type"] in ["s", "inlineStr", "str"] and norm(text(cell))
        ),
        "",
    )


def select(row, columns):
    return [cell for cell in row["cells"] if column_of(cell) in columns and number(cell) is not None]


def span(sheet, cell):
    return next(
        (span_columns(mergedRange) for mergedRange in sheet["merges"] if mergedRange.split(":")[0] == cell["address"]), {column_of(cell)}
    )


def resolve(sheet, year):
    head = [cell for row in items(sheet)[:15] for cell in row["cells"]]
    dates = [(cell, int(yearMatch[1])) for cell in head if (yearMatch := YEAR.fullmatch(text(cell)))]
    hits = [cell for cell, dateYear in dates if dateYear == year]
    if len(hits) > 1:
        group = set()
        for cell in head:
            if text(cell).lower() in ["all funds", "consolidated"]:
                group.update(span(sheet, cell))
        funds = {column_of(cell) for cell in head if re.fullmatch(r"F\d{3}", text(cell), re.IGNORECASE)}
        combined = [cell for cell in hits if column_of(cell) in group - funds]
        if len(combined) == 1 and funds:
            return span(sheet, combined[0]), "all funds " + combined[0]["address"]
        return set(), "duplicate year"
    if hits:
        cell = hits[0]
        columns = span(sheet, cell)
        if not_actual(norm(text(headCell)) for headCell in head if column_of(headCell) in columns):
            return set(), "column meaning conflict"
        if len(columns) == 1 and any(
            column_of(cell) in columns
            and re.fullmatch(r"f\d{3}|general fund|special education fund|trust fund", norm(text(cell)))
            for cell in head
        ):
            return set(), "fund column only"
        nextrow = coordinate_from_string(cell["address"])[1] + 1
        totals = [
            column_of(cell)
            for cell in head
            if column_of(cell) in columns
            and coordinate_from_string(cell["address"])[1] == nextrow
            and norm(text(cell)) == "total"
        ]
        if len(totals) == 1:
            return set(totals), "fund total " + cell["address"]
        return columns, cell["address"]
    if (
        not dates
        and year == int(sheet["report_year"])
        and re.search(r"december\s+31,?\s+" + str(year), heading(sheet))
        and "comparative" not in heading(sheet)
    ):
        notes = {
            column_of(cell)
            for cell in head
            if norm(text(cell)) in ["note", "notes"] or text(cell).lower() in ("note", "notes")
        }
        values = [
            {column_of(cell) for cell in row["cells"] if number(cell) is not None} - notes
            for row in items(sheet)
            if label(row).startswith("total ")
            or label(row) in ("current operating expenses", "surplus deficit for the period")
        ]
        values = [value for value in values if value]
        if len(values) >= 2 and len(values[0]) == 1 and all(value == values[0] for value in values):
            return values[0], "single dated column"
    return set(), "year unresolved"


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
    if re.search(r"\bfinancial performance\b|income (?:and )?expenses\b", title):
        return "performance"
    return "other"


patterns = {
    "assets": r"total assets",
    "liabilities": r"total liabilities",
    "equity": r"(?:total )?(?:government equity(?: end(?:ing)?)?|net assets equity|equity)",
    "revenue": r"total (?:revenues?|income|local taxes and revenues)",
    "expenses": r"(?:(?:total )?current operating expenses|total expenses)",
}


def subtotal(sheet, columns):
    parts = []
    for name in ("total current assets", "total non current assets"):
        cells = [cell for row in items(sheet) if label(row) == name for cell in select(row, columns)]
        if len(cells) != 1:
            return []
        parts.extend(cells)
    first, second = parts
    return [
        row
        for row in items(sheet)
        if not label(row)
        for cell in select(row, columns)
        if column_of(first) == column_of(second) == column_of(cell)
        and (cell.get("formula") or "").replace("$", "")
        in (first["address"] + "+" + second["address"], second["address"] + "+" + first["address"])
        and display(number(cell)) == display(number(first) + number(second))
    ]


def aligned(sheet, grouped, cols):
    other, _ = resolve(sheet, int(sheet["report_year"]) - 1)
    if len(other) != 1 or len(cols) != 1 or other == cols:
        return set()
    amounts = []
    for group in grouped.values():
        if len(group) != 1 or select(group[0], cols) or len(select(group[0], other)) != 1:
            return set()
        extra = [cell for cell in group[0]["cells"] if column_of(cell) not in other and number(cell) is not None]
        if len(extra) != 1:
            return set()
        amounts.extend(extra)
    alternateColumns = {column_of(amount) for amount in amounts}
    first, second, third = map(number, amounts)
    return alternateColumns if len(alternateColumns) == 1 and display(first) == display(second + third) else set()


def figures(sheet, kind):
    keys = LINES[:3] if kind == "position" else LINES[3:]
    grouped = {groupKey: [row for row in items(sheet) if re.fullmatch(patterns[groupKey], label(row))] for groupKey in keys}
    if sum(bool(group) for group in grouped.values()) < 2:
        return
    for key, prefix in (("equity", "government equity"), ("expenses", "total ")):
        if key in grouped:
            grouped[key] = [row for row in grouped[key] if label(row).startswith(prefix)] or grouped[key]
    units = scaled(heading(sheet))
    printedYears = " | ".join(
        cell["address"] + "=" + text(cell)
        for row in items(sheet)[:15]
        for cell in row["cells"]
        if YEAR.fullmatch(text(cell))
    )
    for period, year in [("C", int(sheet["report_year"])), ("B", int(sheet["report_year"]) - 1)]:
        cols, axis = resolve(sheet, year)
        if period == "C" and kind == "position" and (alternate := aligned(sheet, grouped, cols)):
            cols = alternate
            axis += " shifted to " + next(iter(cols)) + " balanced"
        for groupKey, group in grouped.items():
            evidence = "label"
            if groupKey == "assets" and not group and cols:
                group = subtotal(sheet, cols)
                evidence = "subtotal formula"
            cells = [cell for row in group for cell in select(row, cols)]
            reason = (
                axis
                if not cols
                else "missing label"
                if not group
                else "multiple amounts"
                if len(cells) > 1
                else "uncached formula"
                if not cells
                and any(
                    column_of(cell) in cols and "formula" in cell and not text(cell) for row in group for cell in row["cells"]
                )
                else "no amount"
                if not cells
                else "check units"
                if units
                else "read"
            )
            cell = cells[0] if reason == "read" else {}
            yield (
                (sheet["sha256"], groupKey, period),
                {
                    "sheet": sheet["sheet"],
                    "headers": printedYears,
                    "unit": "scale unresolved" if units else "PHP assumed",
                    "candidates": " | ".join(
                        cell["address"] + "=" + text(cell)
                        for row in group
                        for cell in row["cells"]
                        if number(cell) is not None
                    ),
                    "evidence": evidence,
                    "axis": axis,
                    "labels": " | ".join(label(row) for row in group),
                    "cell": cell.get("address", ""),
                    "raw": cell.get("value", ""),
                    "formula": cell.get("formula", ""),
                    "value": display(number(cell)) if cell else "",
                    "status": reason,
                },
            )


def run():
    inventory = []
    hits = defaultdict(list)
    for sheet in tabs():
        kind = role(sheet)
        inventory.append(
            {field: sheet[field] for field in ("file", "sha256", "sheet", "kind", "state")} | {"role": kind}
        )
        if kind in ("position", "performance"):
            for key, figure in figures(sheet, kind):
                hits[key].append(figure)
    save("sheets", inventory)
    rows = []
    for row in read(DATA / "financial-statements/index.csv"):
        if row["kind"] != "fs_workbook":
            continue
        for line in LINES:
            for period in ("C", "B"):
                choices = hits[row["sha256"], line, period]
                best = [choice for choice in choices if choice["cell"]] or choices
                chosen = (
                    best[0]
                    if len(best) == 1
                    else {
                        "status": "multiple sheets" if best else "no statement",
                        "sheet": " | ".join(choice["sheet"] for choice in best),
                        "cell": "",
                        "value": "",
                    }
                )
                rows.append(
                    {
                        "town": row["municipality"],
                        "year": row["report_year"],
                        "file": row["file"],
                        "sha256": row["sha256"],
                        "line": line,
                        "period": period,
                        "fiscal_year": int(row["report_year"]) - (period == "B"),
                    }
                    | dict.fromkeys(("headers", "axis", "formula", "labels"), "")
                    | chosen
                )
    save("book", rows)
