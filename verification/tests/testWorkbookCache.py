"""Fail closed on a missing source, an altered formula or an incomplete cache."""

import json
from zipfile import ZipFile

import pytest

from sampaguita.core.shared import ARCHIVE, CACHE, DATA, sha, write_csv
from sampaguita.readers.worksheetDecoder import sheets
from verification.checks.workbookCache import verified_sheets


@pytest.mark.parametrize("damage", ["none", "hash", "value", "formula", "extra", "missing", "manifest"])
def test_compare_workbook_cache(damage, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for directory in (CACHE, ARCHIVE, DATA / "financial-statements"):
        directory.mkdir(parents=True)
    path = DATA / "book.xlsx"
    with ZipFile(path, "w") as book:
        book.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Ledger" r:id="a"/></sheets></workbook>',
        )
        book.writestr(
            "xl/_rels/workbook.xml.rels",
            '<rels><item Id="a" Target="worksheets/sheet1.xml"/></rels>',
        )
        book.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="2"><c r="A2"><f>1+2</f><v>3</v></c></row></sheetData></worksheet>',
        )
    info = {"file": path.name, "report_year": "2025", "kind": "fs_workbook", "sha256": sha(path)}
    write_csv(DATA / "financial-statements/index.csv", [info | {"municipality": "Test"}])
    with ZipFile(path) as book:
        [worksheet] = sheets(book)
    sheet = info | {"town": "Test"} | worksheet
    if damage == "hash":
        path.write_bytes(b"changed")
    elif damage in ("value", "formula"):
        sheet["rows"][0]["cells"][0][damage] = "4"
    cache = CACHE / "sheets.jsonl"
    copies = {"missing": 0, "extra": 2}.get(damage, 1)
    cache.write_text((json.dumps(sheet) + "\n") * copies, encoding="utf8")
    entry = {"path": cache.as_posix(), "sha256": sha(cache)}
    write_csv(ARCHIVE / "cache.csv", [entry] * (2 if damage == "manifest" else 1))
    if damage == "none":
        assert list(verified_sheets()) == [sheet]
    else:
        with pytest.raises(ValueError):
            list(verified_sheets())
