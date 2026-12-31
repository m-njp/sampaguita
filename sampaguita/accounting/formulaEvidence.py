"""Separate a printed caption, a workbook calculation and an inferred cross-document link."""

import re
from collections import defaultdict
from decimal import Decimal

import pypdfium2 as pdfium

from sampaguita.core.shared import ARCHIVE, DATA, read, save, sha
from verification.packages.verifyFormulaEvidence import PRIORITY, caption_status


def pages(file, checksum):
    path = DATA / file
    if sha(path) != checksum:
        raise ValueError(f"Source changed {file}")
    document = pdfium.PdfDocument(path)
    result = []
    try:
        for page in document:
            text = page.get_textpage()
            result.append(" ".join(text.get_text_bounded().split()))
            text.close()
            page.close()
    finally:
        document.close()
    return result


def mentions(texts, value):
    amount = Decimal(value)
    forms = (f"{amount:,.2f}", f"{amount:.2f}")
    amountPattern = re.compile(r"(?<![\d,.])(?:" + "|".join(map(re.escape, forms)) + r")(?!\d)")
    return ", ".join(str(pageNumber) for pageNumber, pageText in enumerate(texts, 1) if amountPattern.search(pageText))


def assess(transfer, record, texts, byRole):
    line = transfer["line"]
    key = "expense" if line == "expenses" else "revenue"
    side = "net" if record["record"] == "net" else "out" if line == "expenses" else "in"
    cells = record[side + "_cells"]
    raw = record[line + "_raw"]
    page = int(record[line + "_page"])
    gap = record[key + "_gap"]
    legs = byRole[side]
    verified = all(leg["match"] == "True" for leg in legs)
    if not legs or not verified:
        raise ValueError("Missing source cell checks")
    amount = sum(Decimal(leg["reread"]) for leg in legs)
    if Decimal(record["pdf_" + line]) - Decimal(record[line + "_base"]) != Decimal(gap) or abs(amount) != Decimal(
        gap
    ):
        raise ValueError("Amount mismatch")
    status = caption_status(raw, line, cells)
    rowPresent = " ".join(raw.split()) in texts[page - 1]
    if not rowPresent:
        status = "review source text"
    close = byRole["closing"][0]
    return {
        field: transfer[field] for field in ("town", "year", "line", "file", "page", "workbook", "sheet", "flagged")
    } | {
        "period": record["period"],
        "fiscal_year": record["fiscal_year"],
        "pdf_sha256": record["pdf_sha256"],
        "workbook_sha256": record["workbook_sha256"],
        "pdf_row": raw,
        "pdf_row_found": rowPresent,
        "printed_total": record["pdf_" + line],
        "header_page": record[line + "_header_page"],
        "base_cell": record[line + "_cell"],
        "base": record[line + "_base"],
        "base_formula": record[line + "_formula"],
        "adjustment_role": side,
        "adjustment_cells": cells,
        "difference": gap,
        "residual": record[key + "_residual"],
        "closing_cell": close["cell"],
        "closing_formula": close["formula"],
        "recalculated_surplus": close["recalculated"],
        "gap_seen_on_pages": mentions(texts, gap),
        "base_seen_on_pages": mentions(texts, record[line + "_base"]),
        "classification": status,
        "direct_link": "not established",
    }


def run():
    ledger = read(ARCHIVE / "gap_review.csv")
    records = {(reconciliation["pdf"], reconciliation["period"]): reconciliation for reconciliation in read(ARCHIVE / "reconciliation.csv")}
    sources = defaultdict(lambda: defaultdict(list))
    for transferCheck in read(ARCHIVE / "transfer_checks.csv"):
        sources[transferCheck["workbook"], transferCheck["sheet"], transferCheck["period"]][transferCheck["role"]].append(transferCheck)
    groups = defaultdict(list)
    for transfer in ledger:
        transfer.update(
            evidence="outside performance" if transfer["assessment"] == "outside performance" else "open",
            direct_link="not established",
        )
        if transfer["reconciled"]:
            groups[transfer["file"]].append(transfer)
    proof = []
    for file, group in groups.items():
        texts = pages(file, records[file, "C"]["pdf_sha256"])
        for transfer in group:
            findings = []
            for reconciledPage in transfer["reconciled"].split():
                record = records[file, reconciledPage]
                row = assess(transfer, record, texts, sources[transfer["workbook"], transfer["sheet"], reconciledPage])
                proof.append(row)
                findings.append(row["classification"])
            transfer["evidence"] = next(evidenceType for evidenceType in PRIORITY if evidenceType in findings)
    save("line_evidence", proof, ("file", "line", "period", "classification", "direct_link"))
    save("gap_review", ledger)
