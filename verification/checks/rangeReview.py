"""Independently recalculate direct vertical SUMs on source XML cells for the review ledger."""

import re
from decimal import Decimal

LIMIT = Decimal("0.05")


def direct_sum(address, cells):
    column = address.rstrip("0123456789")
    cell = cells[address]
    formula = (cell.get("formula") or "").strip().upper().replace("$", "")
    match = re.fullmatch(rf"=?\+?SUM\(\s*{column}(\d+)\s*:\s*{column}(\d+)\s*\)", formula)
    if not match or cell["type"] != "n" or not cell.get("value"):
        return None
    start, end = map(int, match.groups())
    if not 1 <= start <= end < int(address[len(column) :]):
        return None
    values = operands(column, start, end, cells)
    if values is None or abs(sum(values.values()) - Decimal(cell["value"])) > LIMIT:
        return None
    return column, start, end, sum(values.values())


def operands(column, start, end, cells):
    values = {}
    for rowNumber in range(start, end + 1):
        address = f"{column}{rowNumber}"
        cell = cells.get(address)
        if cell is None:
            continue
        if cell["type"] != "n" or cell.get("value") in (None, ""):
            return None
        values[address] = Decimal(cell["value"])
    return values


def review_row(sheet, finding):
    cells = {cell["address"]: cell for row in sheet["rows"] for cell in row["cells"]}
    for edge in finding["boundaries"]:
        parent, peer = edge["parent"], edge["reference"]
        target, reference = direct_sum(parent, cells), direct_sum(peer, cells)
        if not target or not reference:
            continue
        column, start, end, original = target
        other, left, right, _ = reference
        if not (left <= start <= end <= right and column != other):
            continue
        extended = operands(column, left, right, cells)
        if extended is None:
            continue
        delta = sum(extended.values()) - original
        if abs(delta) <= LIMIT or delta != edge["range_delta"]:
            continue
        outside = [
            f"{address}={value}"
            for address, value in extended.items()
            if value and not start <= int(address[len(column) :]) <= end
        ]
        return {
            "town": sheet["town"],
            "year": sheet["report_year"],
            "file": sheet["file"],
            "sha256": sheet["sha256"],
            "sheet": sheet["sheet"],
            "sheet_state": sheet["state"],
            "label": finding["label"],
            "cell": parent,
            "formula": cells[parent]["formula"],
            "stored": cells[parent]["value"],
            "recomputed": original,
            "peer": peer,
            "peer_formula": cells[peer]["formula"],
            "peer_stored": cells[peer]["value"],
            "outside_terms": " | ".join(outside),
            "change_if_extended": delta,
        }
    return None
