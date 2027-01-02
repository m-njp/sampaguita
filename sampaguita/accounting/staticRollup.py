import re
from collections import defaultdict
from decimal import Decimal
from functools import reduce

from sampaguita.core.policy import load_policy

TOLERANCE = load_policy().tolerances["equationPesos"]
ZERO = Decimal(0)
TEXT = ("s", "str", "inlineStr")
SUM = re.compile(r"=?\+?SUM\(\s*(\$?)([A-Z]{1,3})(\$?)([1-9]\d*)\s*:\s*(\$?)\2(\$?)([1-9]\d*)\s*\)", re.I)


def has_formulas(sheet):
    return any("formula" in cell for row in sheet["rows"] for cell in row["cells"])


def column_of(cell):
    return cell["address"].rstrip("0123456789")


def place_of(address):
    return reduce(lambda place, letter: 26 * place + ord(letter) - ord("A") + 1, address.rstrip("0123456789"), 0)


def numeric(cell):
    return Decimal(cell["value"]) if cell["type"] == "n" and cell.get("value") not in (None, "") else None


def numbers_in(row):
    return {column_of(cell): value for cell in row["cells"] if (value := numeric(cell)) is not None}


def source_of(sheet, row):
    words = [(cell.get("value") or "").strip() for cell in row["cells"] if cell["type"] in TEXT]
    return {key: sheet[key] for key in ("file", "sha256", "sheet", "town", "report_year")} | dict(
        sheet_state=sheet.get("state", "visible"), label=" ".join(word for word in words if word not in ("P", "₱", "-", ""))
    )


def vertical_sum(cell, row, shared):
    attrs = cell.get("attributes", {})
    isShared = attrs.get("t") == "shared"
    if isShared and cell.get("formula"):
        shared[attrs["si"]] = (cell, row)
    master, origin = shared.get(attrs["si"], (cell, row)) if isShared else (cell, row)
    match = SUM.fullmatch((master.get("formula") or "").strip())
    if not match or match[2].upper() != column_of(master):
        return None
    if column_of(master) != column_of(cell) and (match[1] or match[5]):
        return None
    start, end = sorted(int(line) + (0 if fixed else row - origin) for fixed, line in ((match[3], match[4]), (match[6], match[7])))
    if start < 1:
        return None
    return dict(
        cell=cell["address"],
        formula=master["formula"],
        formula_cell=master["address"],
        start_row=start,
        end_row=end,
        value=numeric(cell),
        error=cell.get("value") if cell["type"] == "e" else None,
        self_reference=start <= row <= end,
    )


def left_out(formulas, columns):
    usable = [formula for formula in formulas if formula["value"] is not None and not formula["self_reference"]]
    for parent in usable:
        column = parent["cell"].rstrip("0123456789")
        start, end, seen = parent["start_row"], parent["end_row"], {(parent["start_row"], parent["end_row"])}
        for peer in usable:
            left, right = peer["start_row"], peer["end_row"]
            if (left, right) in seen or left > start or right < end:
                continue
            seen.add((left, right))
            extra = {row: value for row, value in columns[column].items() if value and (left <= row < start or end < row <= right)}
            delta = sum(extra.values(), ZERO)
            for row, value in extra.items():
                yield dict(cell=f"{column}{row}", value=value, parent=parent["cell"], reference=peer["cell"], range_delta=delta)


def formula_ranges(sheet):
    columns, shared = defaultdict(dict), {}
    for row in sheet["rows"]:
        for column, value in numbers_in(row).items():
            columns[column][int(row["row"])] = value
    for row in sheet["rows"]:
        found = [vertical_sum(cell, int(row["row"]), shared) for cell in row["cells"] if "formula" in cell]
        formulas = [formula for formula in found if formula]
        if len({(formula["start_row"], formula["end_row"]) for formula in formulas}) < 2:
            continue
        boundaries = list(left_out(formulas, columns))
        yield source_of(sheet, row) | dict(
            status="FORMULA_RANGE_ASYMMETRY",
            cell=formulas[0]["cell"],
            formulas=formulas,
            boundaries=boundaries,
            nonzero_impact=any(abs(boundary["range_delta"]) > TOLERANCE for boundary in boundaries),
        )


def omitted_edges(rows, values, residuals, sums, nonzero):
    for column, residual in residuals.items():
        hasNeighbor = any(other != column and abs(place_of(other) - place_of(column)) <= 2 for other in sums)
        edges = [row for row in (rows[0], rows[-1]) if abs(residual + values[row][column]) <= TOLERANCE]
        if abs(residual) > TOLERANCE and hasNeighbor and nonzero[column] >= 3 and len(edges) == 1:
            yield column, edges[0]


def solve_row(total, values, starts, labels):
    sums = dict.fromkeys(values[total], ZERO)
    nonzero, rows, cursor = dict.fromkeys(sums, 0), [], total - 1
    while cursor in values and len(sums) >= 2:
        start, verified = starts.get(cursor, (cursor, values[cursor]))
        sums = {column: amount + values[cursor][column] for column, amount in sums.items() if column in verified}
        for column in sums:
            nonzero[column] += bool(values[cursor][column])
        rows.append(cursor)
        cursor = start - 1
        residuals = {column: values[total][column] - sums[column] for column in sums if nonzero[column] >= 2}
        matches = [column for column, residual in residuals.items() if abs(residual) <= TOLERANCE]
        if len(rows) < 2 or not matches or (labels and labels.isdisjoint([total, *rows])):
            continue
        isVerified, edges = len(matches) >= 2, dict(omitted_edges(rows, values, residuals, sums, nonzero))
        if not isVerified and not edges:
            continue
        if isVerified:
            starts[total] = (start, frozenset(matches))
        for column, residual in residuals.items():
            finding = dict(
                cell=f"{column}{total}",
                value=values[total][column],
                computed=sums[column],
                residual=residual,
                start_row=start,
                end_row=total - 1,
                children=[f"{column}{row}" for row in reversed(rows)],
                siblings=[f"{peer}{total}" for peer in matches if peer != column],
            )
            if column in edges:
                edge = edges[column]
                yield finding | dict(status="ARITHMETIC_DISCREPANCY", omitted_cell=f"{column}{edge}", omitted_value=values[edge][column])
            elif isVerified and column in matches:
                yield finding | dict(status="VERIFIED_ROLLUP")
        return


def has_words(row):
    return any(cell["type"] in TEXT and re.search(r"[A-Za-z]{2}", cell.get("value") or "") for cell in row["cells"])


def static_trees(sheet):
    values, starts = {}, {}
    labels = {int(row["row"]) for row in sheet["rows"] if has_words(row)}
    for row in sheet["rows"]:
        number, amounts = int(row["row"]), numbers_in(row)
        if len(amounts) >= 2:
            values[number] = amounts
            for finding in solve_row(number, values, starts, labels):
                yield source_of(sheet, row) | finding


def audit_sheet(sheet):
    return list(formula_ranges(sheet) if has_formulas(sheet) else static_trees(sheet))
