import shutil
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from sampaguita.accounting.reconciliation import component_check
from sampaguita.core.shared import ARCHIVE, display, number, read, scaled, sha, tabs
from sampaguita.readers.statementColumns import resolve
from verification.packages.verifyFormulaEvidence import caption_status, review


def test_original_cohort():
    frozen = Path("reference/formulaEvidenceOriginal.csv")
    assert sha(frozen).upper() == "2D7F254AFE1971696F5BDA8A06BD0151EA367EF6E332E11A85C5E1A185EC3EF8"
    old = read(frozen)
    keys = {(row["file"], row["line"]): row["flagged"] for row in old}
    gaps = read(ARCHIVE / "gap_review.csv")
    full = [gap for gap in gaps if gap["flagged"] and gap["reconciled"] == gap["flagged"]]
    assert {(gap["file"], gap["line"]): gap["flagged"] for gap in full} == keys
    assert len(full) == len(keys) == 111
    assert Counter(gap["evidence"] for gap in full) == {
        "arithmetic only": 102,
        "category stated": 8,
        "category conflict": 1,
    }
    proof = [row for row in read(ARCHIVE / "line_evidence.csv") if (row["file"], row["line"]) in keys]
    assert len(proof) == 199
    assert all(
        row["pdf_row_found"] == "True"
        and row["direct_link"] == "not established"
        and Decimal(row["residual"]) == 0
        for row in proof
    )
    assert Counter(row["classification"] for row in proof) == {
        "arithmetic only": 185,
        "category stated": 13,
        "category conflict": 1,
    }
    baggao = {(row["line"], row["period"]): row for row in proof if row["town"] == "Baggao" and row["year"] == "2021"}
    assert baggao["expenses", "C"]["classification"] == "category stated"
    assert baggao["expenses", "C"]["closing_formula"] == "F22+F26+F27+F28"
    assert baggao["revenue", "B"]["classification"] == "category conflict"
    assert baggao["revenue", "B"]["difference"] == "29953366.00"
    review(ARCHIVE)


@pytest.mark.parametrize(
    "text",
    [
        "Total income 100",
        "Income excludes subsidies 100",
        "Income does not include transfers 100",
        "Income 100 includes subsidies",
        "Income before transfers 100",
    ],
)
def test_caption_scope(text):
    assert caption_status(text, "revenue", "X3 transfer from nga") == "arithmetic only"


@pytest.mark.parametrize(
    "text",
    [
        "In Thousands of Pesos",
        "In Thousand Pesos",
        "Amounts in PHP 000",
        "In ₱'000",
        "in Philippine Peso, thousands",
        "PHP millions",
    ],
)
def test_units(text):
    assert scaled(text)
    assert not scaled("Amounts in Philippine Pesos")


def test_components_and_formula():
    sheet = {
        "rows": [
            {"hidden": "0", "row": str(position), "cells": [{"address": f"C{position}", "type": "n", "value": str(value)}]}
            for position, value in enumerate([2022, 90, 10, 100, 75, 75, 25, 10, -4, 31], 1)
        ]
    }
    document = {
        "axis": "C1",
        "revenue_cell": "C4",
        "expenses_cell": "C6",
        "revenue_base": "100",
        "expenses_base": "75",
        "closing": "31",
        "revenue_formula": "",
        "expenses_formula": "",
        "closing_formula": "C7+C8+C9",
        "in_cells": "C8 10",
        "out_cells": "C9 -4",
        "net_cells": "",
    }
    assert component_check(sheet, document) == ""
    assert component_check(sheet, document | {"closing_formula": "UnknownName"}) == "unsupported formula"
    assert component_check(sheet, document | {"closing_formula": "C7+C8"}) == "formula conflict"
    assert (
        component_check(sheet, document | {"revenue_base": "99", "in_cells": "C8 11"}) == "component conflict"
    )


def test_fund_axis():
    sheet = {
        "rows": [
            {"hidden": "0", "cells": [{"address": f"D{position}", "type": "s", "value": value}]}
            for position, value in enumerate(["F101", "2025"], 1)
        ],
        "merges": [],
    }
    assert resolve(sheet, 2025) == (set(), "fund column only")


def test_large_decimal_preserves_centavos():
    amount = Decimal("12345678901234.17")
    assert display(amount) == amount


def test_unjustified_classification_is_rejected(tmp_path):
    for name in ("reconciliation", "gap_review", "transfer_checks", "line_evidence"):
        shutil.copyfile(ARCHIVE / (name + ".csv"), tmp_path / (name + ".csv"))
    path = tmp_path / "line_evidence.csv"
    path.write_text(
        path.read_text(encoding="utf8").replace("arithmetic only", "category stated", 1), encoding="utf8"
    )
    with pytest.raises(ValueError, match="Unsupported caption classification"):
        review(tmp_path)


def test_repeat_amounts_are_locators_only():
    cohort = {(evidenceRow["file"], evidenceRow["line"]) for evidenceRow in read("reference/formulaEvidenceOriginal.csv")}
    targets = {}
    for evidenceRow in read(ARCHIVE / "line_evidence.csv"):
        if (evidenceRow["file"], evidenceRow["line"]) in cohort:
            targets.setdefault((evidenceRow["town"], evidenceRow["year"]), {}).setdefault(
                Decimal(evidenceRow["printed_total"]), []
            ).append(evidenceRow)
    hits = []
    for tab in tabs():
        amounts = targets.get((tab["town"], tab["report_year"]))
        if not amounts:
            continue
        for row in tab["rows"]:
            for cell in row["cells"]:
                value = number(cell)
                if value is None:
                    continue
                for evidenceRow in amounts.get(display(value), []):
                    assert evidenceRow["classification"] == "arithmetic only"
                    assert evidenceRow["workbook"] == tab["file"]
                    hits.append(
                        (evidenceRow["town"], evidenceRow["year"], evidenceRow["period"], tab["sheet"], cell["address"], cell.get("formula"))
                    )
    assert sorted(hits) == [
        ("Aparri", "2021", "C", "Comparison", "L34", "L33+L19+L13"),
        ("Tuguegarao City", "2019", "B", "Financial Performance", "J22", None),
        ("Tuguegarao City", "2019", "C", "Financial Performance", "J23", None),
    ]
