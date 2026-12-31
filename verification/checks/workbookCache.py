"""Compare the untouched cache to the source OOXML, including formula text and stored values."""

from zipfile import ZipFile

from sampaguita.core.shared import ARCHIVE, CACHE, DATA, read, sha, tabs
from sampaguita.readers.worksheetDecoder import sheets


def verified_sheets():
    cache = CACHE / "sheets.jsonl"
    entries = [row["sha256"] for row in read(ARCHIVE / "cache.csv") if row["path"] == cache.as_posix()]
    if entries != [sha(cache)]:
        raise ValueError("Missing, duplicate or incorrect workbook cache checksum")
    books = read(DATA / "financial-statements/index.csv")
    if not books or len({book["sha256"] for book in books}) != len(books):
        raise ValueError("Empty or duplicate workbook manifest")
    cached = tabs()
    for book in books:
        path = DATA / book["file"]
        if not path.resolve().is_relative_to(DATA.resolve()) or sha(path) != book["sha256"]:
            raise ValueError(f"Workbook identity mismatch: {path}")
        with ZipFile(path) as archive:
            for sheet in sheets(archive):
                source = {
                    "file": book["file"],
                    "town": book["municipality"],
                    "report_year": book["report_year"],
                    "sha256": book["sha256"],
                    "kind": book["kind"],
                    **sheet,
                }
                if next(cached, None) != source:
                    raise ValueError(f"Workbook/cache disagreement: {path} / {sheet['sheet']}")
                yield source
    if next(cached, None) is not None:
        raise ValueError("Unexpected extra sheet in workbook cache")
