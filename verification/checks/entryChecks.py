"""Reproduce the reviewed accounting equations offline. No expression evaluation."""

import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256


def key(row):
    return row["town"], row["year"], row["line"]


def selected(row):
    return row["finding"] == "unexplained discrepancy" or (
        row["finding"] == "same printed amount" and bool(Decimal(row["base_change"] or 0))
    )


def terms(expression):
    if expression == "0":
        return []
    term = r"([AB][EPT]?\.[A-Z]+\d+)(?:#(\d+))?"
    if not re.fullmatch(r"[+-]?" + term + "(?:[+-]" + term + ")*", expression):
        raise ValueError(expression)
    return re.findall(r"([+-]?)" + term, expression)


def literal(formula, index):
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:[+-]\d+(?:\.\d+)?)+", formula):
        raise ValueError("Expected a direct numeric adjustment")
    numbers = [Decimal(number) for number in re.findall(r"[+-]?\d+(?:\.\d+)?", formula)]
    if not 1 <= index <= len(numbers):
        raise ValueError("Invalid formula term")
    return numbers[index - 1], sum(numbers)


def calculations(row, cells):
    checks = []
    for claim in row["calculations"].split():
        field, expression = claim.split("=")
        if field not in ("zero", "revision", "base_change", "a_gap", "b_gap"):
            raise ValueError(field)
        target = Decimal(0) if field == "zero" else Decimal(row[field])
        total = Decimal(0)
        for sign, cellAddress, index in terms(expression):
            cell = cells[cellAddress]
            if cell["scope"] != "consolidated" or cell["state"] not in ("amount", "explicit zero"):
                raise ValueError("Unavailable or fund-level input " + cellAddress)
            value = Decimal(cell["amount"])
            if index:
                value, stored = literal(cell["formula"], int(index))
                if Decimal(cell["amount"]) != stored:
                    raise ValueError("Stale formula " + cellAddress)
            total += -value if sign == "-" else value
        checks.append((field, expression, target, total, target - total))
    return checks


def signature(records):
    fields = ("town", "year", "line", "level", "calculations", "context", "observed", "interpretation")
    content = [[record[field] for field in fields] for record in records]
    return sha256(json.dumps(content, ensure_ascii=False).encode()).hexdigest()


def review(load, root, rows, index):
    selectedRows = {key(row): row for row in rows if selected(row)}
    references = defaultdict(dict)
    for cellRecord in load(root, "entry_cells"):
        refs = references[key(cellRecord)]
        if cellRecord["ref"] in refs or cellRecord["amount"] != cellRecord["reread"] or cellRecord["formula"] != cellRecord["formula_reread"]:
            raise ValueError("Invalid source reread")
        refs[cellRecord["ref"]] = cellRecord
    records = load(root, "entry_review")
    if len(records) != len(selectedRows) or set(references) != set(selectedRows):
        raise ValueError("Cohort changed")
    if signature(records) != "3f6189fa53da79db14fffb9d88fd8fd9141107748ffb6ee25bf9344e83886ab5":
        raise ValueError("Changed review notes or grades")
    counts = Counter()
    for record in records:
        recordKey = key(record)
        row = selectedRows.pop(recordKey)
        cells = references[recordKey]
        for field in (
            "a",
            "b",
            "a_gap",
            "b_gap",
            "base_change",
            "revision",
            "finding",
            "a_pdf",
            "b_pdf",
            "a_page",
            "b_page",
        ):
            if row[field] != record[field]:
                raise ValueError("Changed comparison " + str(recordKey))
        for cellAddress, cellRecord in cells.items():
            prefix, addr = cellAddress.split(".")
            side = prefix[0]
            year = int(row["year"]) - (side == "A")
            source = index[row["town"], year, row["line"], "C" if side == "A" else "B"]
            if addr != cellRecord["cell"] or (len(prefix) == 1 and cellRecord["sheet"] != source["sheet"]):
                raise ValueError("Incorrect cell reference")
            if not prefix.endswith("T") and (
                cellRecord["workbook"] != source["workbook"] or cellRecord["sha256"] != source["workbook_sha256"]
            ):
                raise ValueError("Incorrect source")
        for side in ("a", "b"):
            base = cells[side.upper() + "." + row[side + "_cell"]]
            if any(record[side + "_" + name] != base[name] for name in ("workbook", "sheet", "cell")):
                raise ValueError("Wrong statement citation")
            if Decimal(cells[side.upper() + "." + row[side + "_cell"]]["amount"]) != Decimal(row[side]) - Decimal(
                row[side + "_gap"]
            ):
                raise ValueError("Wrong base")
        refs = set(record["context"].split()) | {"A." + row["a_cell"], "B." + row["b_cell"]}
        for claim in record["calculations"].split():
            refs.update(addr for _, addr, _ in terms(claim.split("=")[1]))
        if refs != set(cells):
            raise ValueError("Missing citation")
        checks = calculations(record, cells)
        if record["level"] in ("formula trace", "arithmetic match") and (
            not checks or any(check[-1] for check in checks)
        ):
            raise ValueError("Unbalanced support")
        if (record["level"] == "formula trace") != ("#" in record["calculations"]):
            raise ValueError("Unsupported formula grade")
        if record["cause"] != "not established" or record["test_residuals"] != " | ".join(
            str(check[-1]) for check in checks
        ):
            raise ValueError("Unsupported explanation")
        counts[record["level"]] += 1
    return {"Review / " + label: count for label, count in sorted(counts.items())}
