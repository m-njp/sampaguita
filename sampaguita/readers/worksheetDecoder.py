"""Decode every stored worksheet. Keep coordinates, formulas and caches together."""

import json
import posixpath
import re
from xml.etree import ElementTree
from zipfile import ZipFile

from sampaguita.core.shared import CACHE, DATA, read, sha

SHEET_NAMESPACE = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RELATIONSHIP_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def string(node):
    return "".join(part.text or "" for part in node.iter(SHEET_NAMESPACE + "t"))


def sheets(archive):
    names = archive.namelist()
    links = {
        element.get("Id"): posixpath.normpath(posixpath.join("xl", element.get("Target"))).lstrip("/")
        for element in ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    }
    strings = (
        [string(element) for element in ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))]
        if "xl/sharedStrings.xml" in names
        else []
    )
    seen = set()
    for sheetElement in ElementTree.fromstring(archive.read("xl/workbook.xml")).iter(SHEET_NAMESPACE + "sheet"):
        path = links[sheetElement.get(RELATIONSHIP_ID)]
        if not path.startswith("xl/worksheets/"):
            continue
        seen.add(path)
        sheet = ElementTree.fromstring(archive.read(path))
        rows = []
        for row in sheet.iter(SHEET_NAMESPACE + "row"):
            cells = []
            for xmlCell in row.iter(SHEET_NAMESPACE + "c"):
                kind = xmlCell.get("t", "n")
                value = xmlCell.findtext(SHEET_NAMESPACE + "v")
                formula = xmlCell.find(SHEET_NAMESPACE + "f")
                if kind == "s" and value:
                    value = strings[int(value)]
                elif kind == "inlineStr":
                    value = string(xmlCell)
                if formula is None and value in (None, ""):
                    continue
                cell = {
                    "address": xmlCell.get("r"),
                    "type": kind,
                    "value": value,
                    "style": xmlCell.get("s"),
                }
                if formula is not None:
                    cell.update(formula=formula.text, attributes=formula.attrib)
                cells.append(cell)
            if cells:
                rows.append({"row": row.get("r"), "hidden": row.get("hidden", "0"), "cells": cells})
        yield {
            "sheet": sheetElement.get("name"),
            "state": sheetElement.get("state", "visible"),
            "rows": rows,
            "merges": [merge.get("ref") for merge in sheet.iter(SHEET_NAMESPACE + "mergeCell")],
        }
    assert seen == {name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)}


def build():
    books = read(DATA / "financial-statements/index.csv")
    sheetCount = 0
    assert len(books) == len({book["sha256"] for book in books})
    with (CACHE / "sheets.jsonl").open("w", encoding="utf8") as stream:
        for book in books:
            file = DATA / book["file"]
            assert sha(file) == book["sha256"], file
            with ZipFile(file) as archive:
                for sheet in sheets(archive):
                    sheetCount += 1
                    stream.write(
                        json.dumps(
                            dict(
                                file=book["file"],
                                town=book["municipality"],
                                report_year=book["report_year"],
                                sha256=book["sha256"],
                                kind=book["kind"],
                                **sheet,
                            ),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
    print(f"Decoded {len(books):,} workbooks and {sheetCount:,} worksheets.")
