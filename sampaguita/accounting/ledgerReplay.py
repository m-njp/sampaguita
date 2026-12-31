"""Reproduce the source ledgers without neural packages or PDF passages."""

import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from sampaguita.accounting import drrmfScreen, interfundReciprocals, staticRollup
from sampaguita.core.shared import CACHE, RESULTS, sha, tabs, write_csv
from verification.checks.rangeReview import review_row
from verification.checks.workbookCache import verified_sheets

OUTPUT = RESULTS / "sourceLedgers"


def encode(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(type(value).__name__)


def write_row(stream, row):
    stream.write(json.dumps(row, default=encode, ensure_ascii=False, separators=(",", ":")) + "\n")


def audit_structure(directory):
    stats = Counter()
    verified = []
    files = set()
    with (directory / "static_rollup.jsonl").open("w", encoding="utf8") as stream:
        for sheet in verified_sheets():
            files.add(sheet["file"])
            formula = staticRollup.has_formulas(sheet)
            stats["formula_sheets" if formula else "static_sheets"] += 1
            stats["source_cells"] += sum(len(sheetRow["cells"]) for sheetRow in sheet["rows"])
            exactRows = Counter()
            for finding in staticRollup.audit_sheet(sheet):
                write_row(stream, finding)
                status = finding["status"]
                stats[status] += 1
                if status == "VERIFIED_ROLLUP" and finding["residual"] == 0:
                    stats["zero_residual_rollups"] += 1
                    exactRows[finding["start_row"], finding["end_row"]] += 1
                if sheet["state"] == "visible":
                    stats["visible_" + status.lower()] += 1
                if status == "FORMULA_RANGE_ASYMMETRY" and finding["nonzero_impact"]:
                    stats["nonzero_range_rows"] += 1
                    if check := review_row(sheet, finding):
                        verified.append(check)
            stats["rows_with_two_exact_rollups"] += sum(rollupCount >= 2 for rollupCount in exactRows.values())
    stats["source_workbooks"] = len(files)
    stats["recalculated_range_rows"] = len(verified)
    stats["visible_recalculated_range_rows"] = sum(verifiedRow["sheet_state"] == "visible" for verifiedRow in verified)
    write_csv(directory / "range_review.csv", verified)
    return stats


def audit_funds(directory, engine, name):
    counts = defaultdict(Counter)
    with (directory / f"{name}.jsonl").open("w", encoding="utf8") as stream:
        for row in engine.reconcile(tabs()):
            write_row(stream, row)
            counts[row.get("fund", "GF_to_TF")][row["status"]] += 1
    return dict(counts)


def run():
    print("Checking workbook identities, original XML and structural findings", flush=True)
    cache = CACHE / "sheets.jsonl"
    initial = sha(cache)
    with TemporaryDirectory(dir=RESULTS) as temp:
        directory = Path(temp)
        structure = audit_structure(directory)
        print("Reconciling fund balances and DRRMF transfers", flush=True)
        summary = {
            "workbook_cache_sha256": initial,
            "structure": structure,
            "reciprocal": audit_funds(directory, interfundReciprocals, "reciprocal"),
            "drrmf_workbook": audit_funds(directory, drrmfScreen, "drrmf_workbook"),
        }
        if sha(cache) != initial:
            raise ValueError("Workbook cache changed during the analysis")
        summary["output_sha256"] = {outputPath.name: sha(outputPath) for outputPath in directory.iterdir()}
        report = json.dumps(summary, indent=2, sort_keys=True)
        (directory / "summary.json").write_text(report + "\n", encoding="utf8")
        OUTPUT.mkdir(exist_ok=True)
        for path in sorted(directory.iterdir(), key=lambda outputPath: outputPath.name == "summary.json"):
            path.replace(OUTPUT / path.name)
        print(report)
        print(f"Saved the source ledgers in {OUTPUT}")
