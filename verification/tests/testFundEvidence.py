"""Independently reread the numeric cells in both fund ledgers with openpyxl."""

import json
from collections import defaultdict
from decimal import Decimal

from openpyxl import load_workbook

from sampaguita.core.shared import DATA, RESULTS, read, sha


def test_saved_fund_evidence_matches_original_workbooks():
    folder = RESULTS / "sourceLedgers"
    manifest = {row["file"]: row["sha256"] for row in read(DATA / "financial-statements/index.csv")}
    sources = defaultdict(lambda: defaultdict(dict))
    for name in ("reciprocal", "drrmf_workbook"):
        with (folder / f"{name}.jsonl").open(encoding="utf8") as ledger:
            for line in ledger:
                for item in json.loads(line)["evidence"]:
                    if item["state"] != "READ":
                        continue
                    path, sheet, cell = item["file"], item["sheet"], item["cell"]
                    assert item["sha256"] == manifest[path]
                    value = Decimal(item["raw"])
                    recorded = sources[path][sheet].setdefault(cell, value)
                    assert recorded == value, (path, sheet, cell)

    checked = 0
    for path, sheets in sources.items():
        assert sha(DATA / path) == manifest[path]
        book = load_workbook(DATA / path, read_only=True, data_only=True, keep_links=False)
        try:
            for sheet, amounts in sheets.items():
                pending = set(amounts)
                for row in book[sheet].iter_rows():
                    for cell in row:
                        address = getattr(cell, "coordinate", None)
                        if address not in pending:
                            continue
                        pending.remove(address)
                        assert cell.data_type == "n" and cell.value is not None
                        actual = Decimal(str(cell.value))
                        assert round(actual, 2) == round(amounts[address], 2), (path, sheet, address)
                        checked += 1
                    if not pending:
                        break
                assert not pending, (path, sheet, pending)
        finally:
            book.close()
    assert (len(sources), sum(map(len, sources.values())), checked) == (83, 244, 491)
