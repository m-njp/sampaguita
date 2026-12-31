"""Compare vertical SUM ranges and infer contiguous roll-ups on static worksheets."""

import re
from collections import defaultdict
from decimal import Decimal

TOLERANCE = Decimal("0.05")
ZERO = Decimal(0)
_SUM = re.compile(
    r"=?\+?SUM\(\s*(\$?)([A-Z]{1,3})(\$?)([1-9]\d*)\s*:\s*(\$?)\2(\$?)([1-9]\d*)\s*\)",
    re.I,
)


def has_formulas(sheet):
    return any("formula" in cell for row in sheet["rows"] for cell in row["cells"])


def _column(cell):
    return cell["address"].rstrip("0123456789")


def _position(column):
    index = 0
    for char in column:
        index = index * 26 + ord(char) - ord("A") + 1
    return index


def _numbers(row):
    return {
        _column(cell): Decimal(cell["value"])
        for cell in row["cells"]
        if cell["type"] == "n" and cell.get("value") not in (None, "")
    }


def _source(sheet, row):
    return {key: sheet[key] for key in ("file", "sha256", "sheet", "town", "report_year")} | {
        "sheet_state": sheet.get("state", "visible"),
        "label": " ".join(
            cell["value"].strip()
            for cell in row["cells"]
            if cell["type"] in ("s", "str", "inlineStr")
            and cell.get("value", "")
            and cell["value"].strip() not in ("P", "₱", "-", "")
        ),
    }


def _vertical_sum(cell, row, shared):
    attrs = cell.get("attributes", {})
    isShared = attrs.get("t") == "shared"
    if isShared and cell.get("formula"):
        shared[attrs["si"]] = (cell, row)
    master, origin = shared.get(attrs["si"], (cell, row)) if isShared else (cell, row)
    match = _SUM.fullmatch((master.get("formula") or "").strip())
    if not match or match[2].upper() != _column(master):
        return None
    if _column(master) != _column(cell) and (match[1] or match[5]):
        return None
    start = int(match[4]) + (0 if match[3] else row - origin)
    end = int(match[7]) + (0 if match[6] else row - origin)
    if min(start, end) < 1:
        return None
    return {
        "cell": cell["address"],
        "formula": master["formula"],
        "formula_cell": master["address"],
        "start_row": min(start, end),
        "end_row": max(start, end),
        "value": Decimal(cell["value"])
        if cell["type"] == "n" and cell.get("value") not in ("", None)
        else None,
        "error": cell.get("value") if cell["type"] == "e" else None,
        "self_reference": min(start, end) <= row <= max(start, end),
    }


def _boundaries(formulas, columns):
    evidence = []
    for parent in formulas:
        column = parent["cell"].rstrip("0123456789")
        start, end = parent["start_row"], parent["end_row"]
        seen = set()
        for peer in formulas:
            left, right = peer["start_row"], peer["end_row"]
            if (left, right) in seen or (left, right) == (start, end):
                continue
            if peer["value"] is None or parent["value"] is None:
                continue
            if peer["self_reference"] or parent["self_reference"] or left > start or right < end:
                continue
            seen.add((left, right))
            extra = {
                row: value
                for row, value in columns[column].items()
                if (left <= row < start or end < row <= right) and value
            }
            delta = sum(extra.values(), ZERO)
            for row, value in extra.items():
                evidence.append(
                    {
                        "cell": f"{column}{row}",
                        "value": value,
                        "parent": parent["cell"],
                        "reference": peer["cell"],
                        "range_delta": delta,
                    }
                )
    return evidence


def formula_ranges(sheet):
    columns = defaultdict(dict)
    for row in sheet["rows"]:
        for column, value in _numbers(row).items():
            columns[column][int(row["row"])] = value

    shared = {}
    for row in sheet["rows"]:
        formulas = []
        for cell in row["cells"]:
            if "formula" in cell:
                entry = _vertical_sum(cell, int(row["row"]), shared)
                if entry:
                    formulas.append(entry)
        if len({(formula["start_row"], formula["end_row"]) for formula in formulas}) < 2:
            continue
        boundaries = _boundaries(formulas, columns)
        yield _source(sheet, row) | {
            "status": "FORMULA_RANGE_ASYMMETRY",
            "cell": formulas[0]["cell"],
            "formulas": formulas,
            "boundaries": boundaries,
            "nonzero_impact": any(abs(boundary["range_delta"]) > TOLERANCE for boundary in boundaries),
        }


def _omitted_edge(rows, values, column, residual, nonzero):
    if nonzero < 3:
        return None
    matches = [row for row in (rows[0], rows[-1]) if abs(residual + values[row][column]) <= TOLERANCE]
    return matches[0] if len(matches) == 1 else None


def _solve_row(total, values, starts, labels):
    sums = dict.fromkeys(values[total], ZERO)
    nonzero = dict.fromkeys(sums, 0)
    rows = []
    cursor = total - 1
    while cursor in values and len(sums) >= 2:
        terms = values[cursor]
        if cursor in starts:
            start, verifiedColumns = starts[cursor]
            terms = {column: terms[column] for column in verifiedColumns}
        else:
            start = cursor
        sums = {column: amount + terms[column] for column, amount in sums.items() if column in terms}
        for column in sums:
            nonzero[column] += bool(terms[column])
        rows.append(cursor)
        cursor = start - 1
        if len(rows) < 2:
            continue
        residuals = {column: values[total][column] - sums[column] for column in sums if nonzero[column] >= 2}
        matches = [column for column, residual in residuals.items() if abs(residual) <= TOLERANCE]
        if not matches:
            continue
        if labels and labels.isdisjoint([total, *rows]):
            continue
        discrepancies = {}
        for column, residual in residuals.items():
            if abs(residual) <= TOLERANCE:
                continue
            if all(abs(_position(other) - _position(column)) > 2 for other in sums if other != column):
                continue
            edge = _omitted_edge(rows, values, column, residual, nonzero[column])
            if edge is not None:
                discrepancies[column] = edge
        if len(matches) < 2 and not discrepancies:
            continue
        if len(matches) >= 2:
            starts[total] = (start, frozenset(matches))
        for column, residual in residuals.items():
            verified = column in matches and len(matches) >= 2
            if not verified and column not in discrepancies:
                continue
            finding = {
                "cell": f"{column}{total}",
                "value": values[total][column],
                "computed": sums[column],
                "residual": residual,
                "start_row": start,
                "end_row": total - 1,
                "children": [f"{column}{row}" for row in reversed(rows)],
                "siblings": [f"{peer}{total}" for peer in matches if peer != column],
            }
            if verified:
                yield finding | {"status": "VERIFIED_ROLLUP"}
            else:
                edge = discrepancies[column]
                yield finding | {
                    "status": "ARITHMETIC_DISCREPANCY",
                    "omitted_cell": f"{column}{edge}",
                    "omitted_value": values[edge][column],
                }
        break


def static_trees(sheet):
    values = {}
    starts = {}
    labels = {
        int(row["row"])
        for row in sheet["rows"]
        if any(
            cell["type"] in ("s", "str", "inlineStr")
            and re.search(r"[A-Za-z]{2}", cell.get("value") or "")
            for cell in row["cells"]
        )
    }
    for row in sheet["rows"]:
        number = int(row["row"])
        amounts = _numbers(row)
        if len(amounts) < 2:
            continue
        values[number] = amounts
        for finding in _solve_row(number, values, starts, labels):
            yield _source(sheet, row) | finding


def audit_sheet(sheet):
    return list(formula_ranges(sheet) if has_formulas(sheet) else static_trees(sheet))
