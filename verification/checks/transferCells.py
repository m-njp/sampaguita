"""Reread the cells and closing formulas used by the transfer review."""

import re
from collections import Counter, defaultdict
from decimal import Decimal

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_from_string

from sampaguita.accounting import formulaEvidence
from sampaguita.core.shared import ARCHIVE, DATA, display, read, save
from verification.checks.sourceCells import as_money


def trace():
    data = read(ARCHIVE / "reconciliation.csv")
    cases = {(row["town"], row["year"], row["period"]): row for row in data}
    cross = []
    for row in read(ARCHIVE / "evidence.csv"):
        if row["comparison"] != "document difference":
            continue
        key = "revenue" if row["line"] == "revenue" else "expense"
        periods = []
        covered = []
        for period, name in (("C", "current"), ("B", "prior")):
            if abs(Decimal(row[name + "_pdf_minus_book"] or 0)) <= Decimal(".01"):
                continue
            result = cases[row["town"], row["year"], period]
            periods.append(period)
            if (
                row["line"] in ("expenses", "revenue")
                and result["result"].startswith("verified")
                and result[key + "_residual"] != ""
                and not Decimal(result[key + "_residual"])
            ):
                covered.append(period)
        disposition = (
            "outside performance"
            if row["line"] not in ("expenses", "revenue")
            else "all flagged amounts reconcile"
            if periods and periods == covered
            else "some flagged amounts reconcile"
            if covered
            else "open"
        )
        cross.append(
            {
                field: row[field]
                for field in (
                    "town",
                    "year",
                    "line",
                    "file",
                    "page",
                    "workbook",
                    "sheet",
                    "current_cell",
                    "prior_cell",
                    "current_pdf_minus_book",
                    "prior_pdf_minus_book",
                )
            }
            | {"flagged": " ".join(periods), "reconciled": " ".join(covered), "assessment": disposition}
        )
    save("gap_review", cross)
    return data


def closing_check(expr, values):
    matched = re.fullmatch(r"SUM\(([A-Z]+)(\d+):\1(\d+)\)", expr)
    if matched:
        column, first, last = matched.groups()
        cells = [("+", column + str(rowNumber)) for rowNumber in range(int(first), int(last) + 1)]
    elif re.fullmatch(r"[A-Z]+\d+(?:[+-][A-Z]+\d+)+", expr):
        cells = re.findall(r"([+-])([A-Z]+\d+)", "+" + expr)
    else:
        return "", ""
    total = Decimal(0)
    refs = []
    for sign, address in cells:
        raw = values.get(address)
        refs.append(f"{sign}{address}={raw}")
        if raw is None and matched:
            continue
        if not isinstance(raw, (int, float, Decimal)):
            return "unsupported", " | ".join(refs)
        total += Decimal(str(raw)) * (-1 if sign == "-" else 1)
    return str(display(total)), " | ".join(refs)


def audit_cells(data):
    targets = defaultdict(list)
    for transferCell in data:
        for side in ("in", "out", "net"):
            for part in transferCell[side + "_cells"].split(" | "):
                if not part:
                    continue
                addr, rest = part.split(" ", 1)
                entry, _, formula = rest.partition(" [")
                amount = entry.split()[-1]
                if not re.fullmatch(r"-?\d+\.\d+", amount) and not entry.endswith("blank cell"):
                    continue
                targets[transferCell["workbook"]].append(
                    (transferCell, side, addr, amount if amount != "cell" else "", formula[:-1])
                )
        if transferCell["closing_cell"] and transferCell["closing"]:
            targets[transferCell["workbook"]].append(
                (transferCell, "closing", transferCell["closing_cell"], transferCell["closing"], transferCell["closing_formula"])
            )
    results = []
    for file, group in targets.items():
        lookup = {}
        for mode in (True, False):
            workbook = load_workbook(DATA / file, data_only=mode, read_only=True, keep_links=False)
            try:
                for sheet in {transferCell["sheet"] for transferCell, *_ in group}:
                    stop = max(
                        coordinate_from_string(address)[1] for transferCell, _, address, *_ in group if transferCell["sheet"] == sheet
                    )
                    lookup[sheet, mode] = {
                        cell.coordinate: cell.value
                        for row in workbook[sheet].iter_rows(max_row=stop)
                        for cell in row
                        if cell.value is not None
                    }
            finally:
                workbook.close()
        for transferCell, side, addr, expected, expression in group:
            sheet = transferCell["sheet"]
            raw = lookup[sheet, True].get(addr)
            cellFormula = lookup[sheet, False].get(addr)
            formula = cellFormula[1:] if isinstance(cellFormula, str) and cellFormula.startswith("=") else ""
            try:
                value = (
                    as_money(raw)
                    if isinstance(raw, str)
                    else str(display(raw))
                    if raw is not None
                    else ""
                )
            except (TypeError, ValueError):
                value = str(raw)
            recalculated, refs = "", ""
            if side == "closing" and formula and transferCell["result"].startswith("verified"):
                recalculated, refs = closing_check(formula.replace("$", "").upper(), lookup[sheet, True])
            results.append(
                {field: transferCell[field] for field in ("town", "year", "period", "workbook", "sheet", "result")}
                | {
                    "role": side,
                    "cell": addr,
                    "expected": expected,
                    "stored": raw,
                    "reread": value,
                    "formula": expression,
                    "formula_reread": formula,
                    "recalculated": recalculated,
                    "precedents": refs,
                    "match": value == expected
                    and formula == expression
                    and (not recalculated or recalculated == expected),
                }
            )
    save("transfer_checks", results)
    print("Independent cell checks", Counter(result["match"] for result in results))


def fund_links(data):
    rows = read(ARCHIVE / "transfer_rows.csv")
    available = defaultdict(list)
    for row in rows:
        if (
            row["kind"] == "annex_workbook"
            and row["section"] == "performance"
            and row["direction"] in ("in", "out", "net")
            and row["scope"] not in ("multiple scopes", "unresolved", "consolidated")
            and row["visibility"] == "0"
        ):
            available[row["town"], row["year"], row["period"], row["direction"]].append(row)
    links = []
    for transferCell in data:
        if transferCell["scope"] != "consolidated":
            continue
        for side in ("in", "out", "net"):
            if transferCell[side + "_state"] not in ("amount", "explicit zero"):
                continue
            candidates = available[transferCell["town"], transferCell["year"], transferCell["period"], side]
            for row in candidates:
                amount = transferCell[side + "_value"]
                tieRecord = (
                    "unknown"
                    if not row["amount"]
                    else "both zero"
                    if amount == row["amount"] == "0.00"
                    else "same signed amount"
                    if amount == row["amount"]
                    else "different"
                )
                links.append(
                    {field: transferCell[field] for field in ("town", "year", "period", "workbook", "sheet")}
                    | {
                        "side": side,
                        "consolidated": transferCell[side + "_cells"],
                        "annex": row["file"],
                        "fund": row["scope"],
                        "fund_sheet": row["sheet"],
                        "fund_axis": row["axis"],
                        "fund_label": row["label_cell"],
                        "fund_cell": row["cell"],
                        "fund_state": row["state"],
                        "fund_value": row["amount"],
                        "fund_formula": row["formula"],
                        "observation": tieRecord,
                    }
                )
    save("fund_links", links)


def run():
    data = trace()
    fund_links(data)
    audit_cells(data)
    formulaEvidence.run()
