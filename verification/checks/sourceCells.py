"""Post-run source checks. Never imported by the extraction or orientation code."""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_from_string

from sampaguita.core.movedPaths import current_path
from sampaguita.core.shared import ARCHIVE, DATA, read, save, sha


def as_money(raw):
    if raw is None:
        return ""
    text = str(raw).strip().lstrip("₱P= ").replace(",", "")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    return str(Decimal(text).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def sample():
    for row in read("reference/visualSampleHashes.csv"):
        if sha(current_path(row["file"])) != row["sha256"]:
            raise ValueError(f"Changed sample file {row['file']}")
    docs = read(DATA / "finances/documents.csv")
    selected = {
        year: min((document for document in docs if document["fiscal_year"] == year), key=lambda document: document["sha256"])
        for year in {document["fiscal_year"] for document in docs}
    }
    ledger = read(ARCHIVE / "evidence.csv")
    rows = {(row["sha256"], row["line"]): row for row in ledger}
    labels = read("reference/visualChecks.csv")
    keys = {(label["year"], label["line"]) for label in labels}
    if (
        len(rows) != len(ledger)
        or len(keys) != len(labels)
        or keys
        != {
            (year, line)
            for year in selected
            for line in ("assets", "liabilities", "equity", "revenue", "expenses")
        }
    ):
        raise ValueError("Missing or duplicate sample rows")
    for row in labels:
        document = selected[row["year"]]
        actual = rows[document["sha256"], row["line"]]
        if actual["file"] != document["file"] or actual["year"] != row["year"] or actual["town"] != document["town"]:
            raise ValueError("Source identity mismatch")
        yield (
            row
            | {field: document[field] for field in ("town", "file", "sha256", "source_url")}
            | {
                "parsed_" + field: actual[field]
                for field in ("page", "left", "right", "change", "current", "prior", "decision")
            }
        )


def cells():
    byFile = defaultdict(lambda: defaultdict(list))
    for row in read(ARCHIVE / "book.csv"):
        if row["cell"]:
            byFile[row["file"]][row["sheet"]].append(row)
    manifests = {document["file"]: document for document in read(DATA / "financial-statements/index.csv")}
    for file, sheets in byFile.items():
        manifest = manifests[file]
        book = load_workbook(DATA / file, read_only=True, data_only=True, keep_links=False)
        try:
            for sheet, targets in sheets.items():
                last = max(coordinate_from_string(target["cell"])[1] for target in targets)
                values = {
                    cell.coordinate: cell.value
                    for row in book[sheet].iter_rows(max_row=last)
                    for cell in row
                    if cell.value is not None
                }
                for target in targets:
                    if target["sha256"] != manifest["sha256"]:
                        raise ValueError("Workbook identity mismatch")
                    raw = values.get(target["cell"])
                    yield {
                        field: target[field]
                        for field in (
                            "town",
                            "year",
                            "file",
                            "sha256",
                            "sheet",
                            "cell",
                            "line",
                            "period",
                            "raw",
                            "value",
                        )
                    } | {
                        "reread": as_money(raw),
                        "direct_xml": as_money(target["raw"]),
                        "source_url": manifest.get("source_url", ""),
                    }
        finally:
            book.close()


def run():
    save("visual_checks", list(sample()))
    save("cell_checks", list(cells()))
