"""Find a specific consolidated asset bridge independently of any learned score."""

import re
from decimal import Decimal

from openpyxl import load_workbook

from sampaguita.accounting.formulaEvidence import pages
from sampaguita.accounting.transferInventory import cell_state
from sampaguita.core.shared import ARCHIVE, DATA, display, number, read, sha, tabs
from sampaguita.readers.statementColumns import items, label


def second(formula, value):
    match = re.fullmatch(r"(\d+(?:\.\d{1,2})?)([+-]\d+(?:\.\d{1,2})?)", formula.replace(" ", ""))
    if match and value is not None:
        first, term = map(Decimal, match.groups())
        if display(first + term) == display(value):
            return term
    return None


def field(rows, column, name):
    hits = [row for row in rows if label(row) == name]
    if len(hits) > 1:
        return "conflicting rows", "", None, ""
    return cell_state(hits[0] if hits else None, {column})


def trace(sheet, observation):
    rows = items(sheet)
    column = re.match(r"[A-Z]+", observation["cell"])[0]
    cells = {cell["address"]: cell for sheetRow in rows for cell in sheetRow["cells"]}
    record = {}
    roles = {}
    for role, name in (
        ("receivable", "receivables"),
        ("payable", "intra agency payables"),
        ("other", "other payables"),
    ):
        state, addr, value, formula = field(rows, column, name)
        record.update(
            {
                role + "_state": state,
                role + "_cell": addr,
                role + "_value": display(value) if value is not None else "",
                role + "_formula": formula,
            }
        )
        roles[role] = second(formula, value)
    term = roles["receivable"]
    record["term"] = term if term is not None else ""
    if term is None or term <= 0:
        return record
    record["payable_match"] = (
        "balance"
        if record["payable_value"] == term
        else "addend"
        if roles["payable"] == term
        else "none"
    )
    record["offset"] = int(roles["other"] == -term)
    if observation["decision"] != "as printed" or observation["workbook_used_for_order"] != "False" or not observation["amount"]:
        record["link"] = "held PDF basis"
        return record
    if display(observation["base"]) - display(observation["amount"]) != term:
        return record
    record["link"] = "held formula path"
    _, subtotal, _, _ = field(rows, column, "total current assets")
    _, noncurrent, _, _ = field(rows, column, "total non current assets")
    if (
        not subtotal
        or not noncurrent
        or observation["formula"] not in (subtotal + "+" + noncurrent, noncurrent + "+" + subtotal)
    ):
        return record
    if cells[observation["cell"]].get("formula") != observation["formula"] or display(number(cells[observation["cell"]])) != display(
        observation["base"]
    ):
        return record
    refs = []
    total = Decimal(0)
    for addr in (subtotal, noncurrent):
        formula = cells.get(addr, {}).get("formula", "")
        sumMatch = re.fullmatch(rf"SUM\({column}(\d+):{column}(\d+)\)", formula, re.IGNORECASE)
        if not sumMatch or not 0 < int(sumMatch[1]) <= int(sumMatch[2]) < int(addr[len(column) :]):
            return record
        inputs = [column + str(rowNumber) for rowNumber in range(int(sumMatch[1]), int(sumMatch[2]) + 1)]
        if set(inputs) & set(refs) or (addr == subtotal and record["receivable_cell"] not in inputs):
            return record
        values = [number(cells.get(inputAddress)) for inputAddress in inputs]
        if (
            None in values
            or number(cells[addr]) is None
            or display(sum(values)) != display(number(cells[addr]))
        ):
            return record
        refs.extend([*inputs, addr])
        total += sum(values)
    if display(total) != display(observation["base"]) or display(total - term) != display(observation["amount"]):
        return record
    refs.append(observation["cell"])
    record["path"] = " | ".join(f"{cellAddress}={cells[cellAddress].get('formula') or cells[cellAddress]['value']}" for cellAddress in refs)
    record["link"] = "formula only"
    reread(observation, record, cells, refs)
    return record


def mentions(text, term):
    token = rf"(?:{re.escape(f'{term:,.2f}')}|{re.escape(f'{term:.2f}')})"
    return bool(
        re.search(
            r"\bintra[\s-]*agency accounts?\s+(?:amounting to|totall?ing|of)\s*(?:PHP|P|₱)?\s*"
            + token
            + r"(?![\d,]|\.\d|\s*(?:million|billion|thousand))",
            text,
            re.IGNORECASE,
        )
    )


def reread(observation, record, cells, refs):
    book = DATA / observation["workbook"]
    if sha(book) != observation["workbook_sha256"]:
        raise ValueError(book)
    refs = set(refs) | {record[role + "_cell"] for role in ("payable", "other") if record[role + "_cell"]}
    for cached in (True, False):
        workbook = load_workbook(book, data_only=cached, read_only=True)
        try:
            sheet = workbook[observation["sheet"]]
            for cellAddress in refs:
                cell = cells.get(cellAddress)
                actual = sheet[cellAddress].value
                if not cached and cell and cell.get("formula"):
                    formulaMatches = actual == "=" + cell["formula"]
                elif cell and number(cell) is not None:
                    formulaMatches = actual is not None and display(actual) == display(number(cell))
                else:
                    formulaMatches = actual in ("", None)
                if not formulaMatches:
                    raise ValueError((book, cellAddress, actual))
        finally:
            workbook.close()
    pdf = pages(observation["file"], observation["sha256"])
    if f"{display(observation['amount']):,.2f}" not in pdf[int(observation["page"]) - 1]:
        raise ValueError(observation["file"])
    record["reread"] = "openpyxl and PDFium"
    found = [pageNumber for pageNumber, pageText in enumerate(pdf, 1) if mentions(pageText, record["term"])]
    record["account_pages"] = " ".join(map(str, found))


def inventory():
    rows = {
        observation["file"]: observation
        for observation in read(ARCHIVE / "observations.csv")
        if observation["line"] == "assets" and observation["period"] == "C"
    }
    lookup = {}
    for observation in rows.values():
        observation["link"] = "outside supported test"
        if observation["scope"] == "consolidated" and observation["status"] == "read" and observation["base"] and observation["cell"]:
            lookup[observation["workbook"], observation["sheet"]] = observation
    for sheet in tabs():
        key = sheet["file"], sheet["sheet"]
        if key in lookup and sheet["kind"] == "fs_workbook" and sheet["state"] == "visible":
            observation = lookup.pop(key)
            if (
                observation["workbook_sha256"] != sheet["sha256"]
                or observation["town"] != sheet["town"]
                or observation["year"] != str(sheet["report_year"])
            ):
                raise ValueError(key)
            observation["link"] = "no supported bridge"
            observation.update(trace(sheet, observation))
    if lookup:
        raise ValueError("Missing selected sheets")
    return rows
