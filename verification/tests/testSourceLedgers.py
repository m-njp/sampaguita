"""Recheck the published source ledger counts, evidence files and dependency boundary."""

import json
import subprocess
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from zipfile import ZipFile

from sampaguita.accounting.ledgerReplay import OUTPUT
from sampaguita.accounting.staticRollup import formula_ranges
from sampaguita.core.shared import CACHE, DATA, read, sha
from sampaguita.readers.worksheetDecoder import sheets
from verification.checks.rangeReview import review_row


def test_standard_library_import_boundary():
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-S",
            "-c",
            "import sys, sampaguita.accounting.ledgerReplay; "
            "assert not {'torch', 'numpy', 'sklearn', 'openpyxl'} & sys.modules.keys()",
        ],
        check=True,
    )


def test_saved_summary_and_ledgers():
    report = json.loads((OUTPUT / "summary.json").read_text(encoding="utf8"))
    assert sha(CACHE / "sheets.jsonl") == report["workbook_cache_sha256"]
    expected = {"static_rollup.jsonl", "range_review.csv", "reciprocal.jsonl", "drrmf_workbook.jsonl"}
    assert {name: sha(OUTPUT / name) for name in expected} == report["output_sha256"]
    for name in ("reciprocal", "drrmf_workbook"):
        counts = defaultdict(Counter)
        with (OUTPUT / f"{name}.jsonl").open(encoding="utf8") as stream:
            for row in map(json.loads, stream):
                counts[row.get("fund", "GF_to_TF")][row["status"]] += 1
                if row["residual"] is None:
                    assert row["status"] in {"INCOMPLETE", "CONFLICT"}
                elif name == "reciprocal":
                    assert Decimal(row["residual"]) == Decimal(row["due_from"]) - Decimal(row["due_to"])
                    assert (abs(Decimal(row["residual"])) > Decimal("0.05")) == (
                        row["status"] in {"NET_POSITION", "IMBALANCE", "PARTIAL_IMBALANCE"}
                    )
                else:
                    assert Decimal(row["residual"]) == Decimal(row["sender"]) - Decimal(row["closing"])
                    assert (Decimal(row["residual"]) > 0) == (row["status"] == "CLOSING_BELOW_SENDER")
        assert counts == report[name]
    totals = Counter()
    with (OUTPUT / "static_rollup.jsonl").open(encoding="utf8") as stream:
        for row in map(json.loads, stream):
            totals[row["status"]] += 1
            if row["status"] == "VERIFIED_ROLLUP" and Decimal(row["residual"]) == 0:
                totals["zero_residual_rollups"] += 1
    assert totals["zero_residual_rollups"] >= 500
    assert totals["ARITHMETIC_DISCREPANCY"] and totals["FORMULA_RANGE_ASYMMETRY"]
    assert all(report["structure"][key] == count for key, count in totals.items())


def test_recompute_visible_range_review_from_originals():
    cases = read(OUTPUT / "range_review.csv")
    assert len({row["file"] for row in cases if row["sheet_state"] == "visible"}) >= 10
    books = {row["file"]: row for row in read(DATA / "financial-statements/index.csv")}
    replay = []
    for file in dict.fromkeys(case["file"] for case in cases):
        book = books[file]
        assert sha(DATA / file) == book["sha256"]
        with ZipFile(DATA / file) as archive:
            for sheet in sheets(archive):
                source = book | sheet | {"town": book["municipality"]}
                for finding in formula_ranges(source):
                    if finding["nonzero_impact"] and (check := review_row(source, finding)):
                        replay.append({key: str(value) for key, value in check.items()})
    assert replay == cases
