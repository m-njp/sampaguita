"""Reconcile printed totals against consolidated statements and named transfers."""

import json
import re
from collections import defaultdict
from decimal import Decimal

from sampaguita.accounting.transferInventory import (
    CLOSE,
    cell_state,
    direction,
    ledger,
    pdf_schedules,
    year_columns,
)
from sampaguita.core.shared import ARCHIVE, display, number, read, save
from sampaguita.readers.statementColumns import column_of, items, label
from verification.checks.transferCells import closing_check


def as_decimal(value):
    return Decimal(value) if value != "" else None


def derive(sheet, scope, source, period, book):
    year = int(sheet["report_year"]) - (period == "B")
    columns, axis = year_columns(sheet, year)
    data = {"sheet": sheet["sheet"], "scope": scope, "scope_cells": source, "axis": axis}
    totals = {}
    for account in ("revenue", "expenses"):
        bookRow = book[sheet["sha256"], period, account]
        totals[account] = bookRow
        data["headers"] = bookRow["headers"]
        data.update(
            {
                account + "_cell": bookRow["cell"],
                account + "_formula": bookRow["formula"],
                account + "_base": bookRow["value"],
            }
        )
    if any(total.get("unit") == "scale unresolved" for total in totals.values()):
        return data | {"record": "check workbook units"}
    if any(total.get("status") == "uncached formula" for total in totals.values()):
        return data | {"record": "uncached formula"}
    if len(columns) != 1 or any(
        not total["cell"] or total["sheet"] != sheet["sheet"] or re.sub(r"\d+$", "", total["cell"]) not in columns
        for total in totals.values()
    ):
        return data | {"record": "unresolved column"}
    start = int(re.search(r"\d+$", data["expenses_cell"])[0])
    tail = [detailRow for detailRow in items(sheet) if int(detailRow["row"]) > start]
    closing = [detailRow for detailRow in tail if CLOSE.fullmatch(label(detailRow))]
    if len(closing) != 1:
        return data | {"record": "conflicting figures" if closing else "missing closing row"}
    end = closing[0]
    status, cell, amount, formula = cell_state(end, columns)
    data.update(
        closing_cell=cell,
        closing_formula=formula,
        closing=display(amount) if amount is not None else "",
        closing_state=status,
    )
    parts = defaultdict(list)
    other = []
    for row in tail:
        if row is end:
            break
        name = label(row)
        state, address, raw, formula = cell_state(row, columns)
        component = direction(name)
        if component in ("in", "out", "net"):
            parts[component].append((state, address, raw, formula, name))
        elif raw and not re.fullmatch(
            r"(?:surplus(?: deficit)? from current operations?|current operating expenses|income from operations|operating income|net operating income)",
            name,
        ):
            other.append(address + " " + name + " " + str(display(raw)))
        elif (
            state in ("uncached formula", "unreadable", "dash")
            or component == "unspecified"
            and not name.endswith("add deduct")
        ):
            other.append(address + " " + name + " " + state)
    data["other_adjustments"] = " | ".join(other)
    for key in ("in", "out", "net"):
        group = parts[key]
        data[key + "_state"] = (
            "missing row" if not group else "multiple rows" if len(group) > 1 else group[0][0]
        )
        data[key + "_cells"] = " | ".join(
            address
            + " "
            + caption
            + " "
            + (str(display(cellAmount)) if cellAmount is not None else state)
            + (" [" + cellFormula + "]" if cellFormula else "")
            for state, address, cellAmount, cellFormula, caption in group
        )
        data[key + "_value"] = (
            display(group[0][2]) if len(group) == 1 and group[0][2] is not None else ""
        )
    if not any(parts.values()):
        return data | {"record": "missing row"}
    if any(len(group) > 1 for group in parts.values()):
        expr = data["closing_formula"].lstrip("+").replace("$", "").upper()
        addresses = [item[1] for side in ("in", "out") for item in parts[side]]
        if (
            parts["net"]
            or not parts["in"]
            or not parts["out"]
            or other
            or not re.fullmatch(r"[A-Z]+\d+(?:\+[A-Z]+\d+)+", expr)
            or sorted(expr.split("+")[1:]) != sorted(addresses)
            or any(
                cellAmount is None or (cellAmount < 0 if side == "in" else cellAmount > 0)
                for side in ("in", "out")
                for _, _, cellAmount, _, _ in parts[side]
            )
        ):
            return data | {"record": "multiple rows"}
        first = expr.split("+")[0]
        subtotal = next((cell for row in tail for cell in row["cells"] if cell["address"] == first), None)
        if (
            not subtotal
            or number(subtotal) is None
            or display(number(subtotal))
            != as_decimal(data["revenue_base"]) - as_decimal(data["expenses_base"])
        ):
            return data | {"record": "multiple rows"}
        data["operating_cell"] = first
        for side in ("in", "out"):
            data[side + "_value"] = sum(display(cellAmount) for _, _, cellAmount, _, _ in parts[side])
    if parts["net"] and (parts["in"] or parts["out"]):
        return data | {"record": "gross and net"}
    return data | {"record": "net" if parts["net"] else "directional"}


def classify(record):
    (
        pdfRevenue,
        pdfExpenses,
        bookRevenue,
        bookExpenses,
        reportedInflow,
        reportedOutflow,
        net,
        closing,
    ) = (
        as_decimal(record.get(field, ""))
        for field in (
            "pdf_revenue",
            "pdf_expenses",
            "revenue_base",
            "expenses_base",
            "in_value",
            "out_value",
            "net_value",
            "closing",
        )
    )
    revenueGap = (
        pdfRevenue - bookRevenue if pdfRevenue is not None and bookRevenue is not None else None
    )
    expenseGap = (
        pdfExpenses - bookExpenses if pdfExpenses is not None and bookExpenses is not None else None
    )
    record.update(
        revenue_gap=revenueGap if revenueGap is not None else "",
        expense_gap=expenseGap if expenseGap is not None else "",
    )
    for field in ("in", "out", "net"):
        record.setdefault(field + "_state", record["record"])
    if record.get("scope") != "consolidated":
        return "insufficient scope" if record.get("scope") else record["record"]
    if record["record"] not in ("net", "directional"):
        return record["record"]
    if revenueGap is None or expenseGap is None:
        return "PDF held"
    if closing is None:
        return "closing unavailable"
    if not revenueGap and not expenseGap:
        return "equal printed totals"
    if record["record"] == "net":
        if net is None:
            return "incomplete legs"
        inflow, outflow = max(net, 0), max(-net, 0)
    else:
        inflow, outflow = (
            reportedInflow,
            abs(reportedOutflow) if reportedOutflow is not None else None,
        )
    if inflow is not None:
        record["revenue_residual"] = revenueGap - inflow
    if outflow is not None:
        record["expense_residual"] = expenseGap - outflow
    lead = (inflow and revenueGap == inflow) or (outflow and expenseGap == outflow)
    if inflow is None or outflow is None:
        return "one leg matches" if lead else "incomplete legs"
    if inflow < 0:
        return "direction conflict"
    record.update(
        workbook_residual=bookRevenue - bookExpenses + inflow - outflow - closing,
        pdf_residual=pdfRevenue - pdfExpenses - closing,
    )
    if record["other_adjustments"]:
        return "other adjustments"
    if record["workbook_residual"]:
        return "conflicting figures"
    if revenueGap == inflow and expenseGap == outflow:
        if (
            record["revenue_current_side"] != record["expenses_current_side"]
            and record["revenue_header_page"] == record["expenses_header_page"]
        ):
            return "conflicting figures"
        if any(
            "[" in record.get(field, "")
            for field in ("closing_formula", "revenue_formula", "expenses_formula")
        ):
            return "external formula"
        if any("[[" in record.get(field + "_cells", "") for field in ("in", "out", "net")):
            return "external formula"
        if not (record.get("scope_cells") and record.get("axis")):
            return "insufficient scope"
        if not record["basis_ok"]:
            return "basis unclear"
        if record["record"] == "net":
            return "verified net arithmetic"
        return "verified directional arithmetic"
    if lead:
        return "one leg matches"
    if not record["pdf_residual"]:
        return "net only match"
    return "unexplained difference"


def component_check(sheet, record):
    anchor = re.search(r"[A-Z]+(\d+)", record["axis"])
    if not anchor:
        return "unresolved component range"
    start = int(anchor[1])
    column = re.match(r"[A-Z]+", record["revenue_cell"])[0]
    visible = items(sheet)
    values = {cell["address"]: number(cell) for row in visible for cell in row["cells"]}
    for line in ("revenue", "expenses"):
        stop = int(re.search(r"\d+$", record[line + "_cell"])[0])
        parts = {}
        for row in visible:
            if not start < int(row["row"]) < stop or re.search(
                r"\b(?:total|subtotal|sub total)\b", label(row)
            ):
                continue
            for cell in row["cells"]:
                if column_of(cell) != column:
                    continue
                value = number(cell)
                if value is None:
                    if "formula" in cell or cell["type"] == "e":
                        return "unreadable component"
                    continue
                parts[cell["address"]] = [str(value), cell.get("formula") or ""]
        record[line + "_items"] = json.dumps(parts, separators=(",", ":"))
        start = stop
        if not parts or display(sum(Decimal(amount) for amount, _ in parts.values())) != Decimal(
            record[line + "_base"]
        ):
            return "component conflict"
        if any(
            "[" in formula or re.search(r"\b(?:INDIRECT|OFFSET)\s*\(", formula, re.IGNORECASE)
            for _, formula in parts.values()
        ):
            return "external or indirect formula"
    for role in ("revenue", "expenses", "closing"):
        expr = record[role + "_formula"]
        if not expr:
            continue
        total, _ = closing_check(expr.replace("$", "").upper(), values)
        if not total or total == "unsupported":
            return "unsupported formula"
        if Decimal(total) != Decimal(record[role + "_base" if role != "closing" else role]):
            return "formula conflict"
    if any(" [" in record[direction + "_cells"] for direction in ("in", "out", "net")):
        return "unsupported transfer formula"
    return ""


def compare(anchors):
    rows = []
    pdf = defaultdict(dict)
    book = {(bookRow["sha256"], bookRow["period"], bookRow["line"]): bookRow for bookRow in read(ARCHIVE / "book.csv")}
    for evidence in read(ARCHIVE / "evidence.csv"):
        if evidence["line"] in ("revenue", "expenses"):
            pdf[evidence["town"], evidence["year"]][evidence["line"]] = evidence
    for key, lines in pdf.items():
        for period, which in (("C", "current"), ("B", "prior")):
            seed = lines["expenses"]
            record = {
                "town": key[0],
                "year": key[1],
                "period": period,
                "fiscal_year": int(key[1]) - (period == "B"),
                "pdf": seed["file"],
                "pdf_sha256": seed["sha256"],
                "workbook": seed["workbook"],
                "workbook_sha256": seed["workbook_sha256"],
            }
            for line, evidence in lines.items():
                record["pdf_" + line] = evidence[which]
                for fieldName in ("page", "raw", "decision", "current_side", "header", "header_page"):
                    record[line + "_" + fieldName] = evidence[fieldName]
            candidates = anchors.get(key, [])
            primary = [candidate for candidate in candidates if candidate[1] == "consolidated"] or candidates
            if not record["workbook"]:
                record["record"] = "unavailable workbook"
            elif not primary:
                record["record"] = "missing statement"
            elif len(primary) != 1:
                record["record"] = "conflicting figures"
            else:
                sheet, scope, source = primary[0]
                if sheet["sha256"] != record["workbook_sha256"] or sheet["file"] != record["workbook"]:
                    raise ValueError("Statement identity conflict")
                record.update(derive(sheet, scope, source, period, book))
                record["basis_ok"] = "operating expenses" in book[sheet["sha256"], period, "expenses"]["labels"]
            record["result"] = classify(record)
            if record["result"].startswith("verified"):
                record["result"] = component_check(sheet, record) or record["result"]
            record["support"] = "arithmetic only" if record["result"].startswith("verified") else ""
            for field in [
                "scope",
                "scope_cells",
                "sheet",
                "axis",
                "in_cells",
                "out_cells",
                "net_cells",
                "closing_cell",
                "closing",
                "closing_formula",
                "revenue_residual",
                "expense_residual",
                "revenue_items",
                "expenses_items",
            ]:
                record.setdefault(field, "")
            rows.append(record)
    save("reconciliation", rows)
    return rows


def run():
    anchors = ledger()
    pdf_schedules()
    return compare(anchors)
