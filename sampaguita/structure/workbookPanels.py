"""Workbook panels and cascade steps 1 to 4 per workbook."""

import hashlib
import json
from collections import defaultdict
from pathlib import Path

from sampaguita.structure.cellReread import read_book
from sampaguita.structure.statementCascade import analyse

PANEL = Path("results/regionOnePanel")
CACHE = Path("cache/sheets.jsonl")
STRUCTURE = ("split", "header", "local")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def textkey(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def development_books(panel=PANEL):
    books = {}
    for member in load(panel / "inventory.json"):
        if "book" in member:
            books[str(member["id"])] = (member, *read_book(panel / member["book"]))
    return books


def cagayan_books(cache=CACHE):
    books, meta = defaultdict(list), {}
    with open(cache, encoding="utf8") as sheetStream:
        for line in sheetStream:
            sheet = json.loads(line)
            if sheet["kind"] != "fs_workbook":
                continue
            books[sheet["sha256"]].append(sheet)
            meta[sheet["sha256"]] = dict(
                id=sheet["sha256"][:12],
                book_sha=sheet["sha256"],
                town=sheet["town"],
                province="Cagayan",
                report_year=int(sheet["report_year"]),
                file=sheet["file"],
            )
    return [(meta[bookKey], books[bookKey]) for bookKey in books]


def pool_books(development=None):
    development = development_books() if development is None else development
    out = [(workbook, sheets, workbook["report_year"]) for workbook, sheets in cagayan_books()]
    return out + [(workbook, sheets, 2024) for workbook, sheets, _ in development.values()]


def group(workbook):
    return f"{workbook['province']}|{workbook['town']}"


def structure(workbook, sheets, reportYear=2024, province=None, **switches):
    from sampaguita.core.entityScrub import scrub

    book = workbook["book_sha"][:12]
    blocks, captions = [], {}
    for sheetPosition, sheet in enumerate(sheets):
        sheet = dict(sheet, sha256=workbook["book_sha"], report_year=reportYear)
        for block in analyse(sheet, f"{book}:{sheetPosition}", reportYear, **switches):
            for row in block["rows"]:
                if row["caption"]:
                    scrubbedCaption = scrub(row["caption"], workbook["town"], province or workbook["province"], reportYear)
                    row["key"] = textkey(scrubbedCaption)
                    row["scrubbed"] = scrubbedCaption
                    captions[row["key"]] = scrubbedCaption
            blocks.append(block)
    return blocks, captions
