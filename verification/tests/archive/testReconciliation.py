from decimal import Decimal

import pytest

from sampaguita.accounting.reconciliation import classify
from sampaguita.accounting.transferInventory import cell_state, context, direction
from sampaguita.core.shared import ARCHIVE, read


def hypothetical():
    return {
        "record": "directional",
        "scope": "consolidated",
        "scope_cells": "X2=Consolidated",
        "axis": "Z9",
        "revenue_base": "100",
        "expenses_base": "75",
        "pdf_revenue": "110",
        "pdf_expenses": "79",
        "closing": "31",
        "in_value": "10",
        "out_value": "-4",
        "basis_ok": True,
        "other_adjustments": "",
        "revenue_current_side": "right",
        "expenses_current_side": "right",
        "revenue_header_page": "1",
        "expenses_header_page": "1",
    }


@pytest.mark.parametrize(
    "patch,outcome",
    [
        ({}, "verified directional arithmetic"),
        ({"out_value": "4"}, "verified directional arithmetic"),
        ({"scope": "general fund"}, "insufficient scope"),
        ({"scope": "multiple scopes"}, "insufficient scope"),
        ({"scope": "unresolved"}, "insufficient scope"),
        ({"out_value": ""}, "one leg matches"),
        ({"pdf_expenses": "79.01"}, "one leg matches"),
        ({"closing": "30.99"}, "conflicting figures"),
        ({"expenses_current_side": "left"}, "conflicting figures"),
        ({"pdf_revenue": "109", "pdf_expenses": "78"}, "net only match"),
        ({"other_adjustments": "J12 3"}, "other adjustments"),
        ({"basis_ok": False}, "basis unclear"),
        ({"record": "multiple rows"}, "multiple rows"),
        ({"closing_formula": "[2]Book!A10"}, "external formula"),
        ({"pdf_expenses": ""}, "PDF held"),
        ({"in_value": "-10"}, "direction conflict"),
        ({"out_value": "0", "pdf_expenses": "75", "closing": "35"}, "verified directional arithmetic"),
    ],
)
def test_accounting_controls(patch, outcome):
    assert classify(hypothetical() | patch) == outcome


def test_empty_is_not_zero():
    row = {"row": "2", "cells": []}
    assert cell_state(None, {"B"})[0] == "missing row"
    assert cell_state(row, {"B"})[:3] == ("blank cell", "B2", None)
    assert cell_state(row, {"B", "C"})[0] == "unresolved column"
    for value, valueType, status in [
        ("0", "n", "explicit zero"),
        ("-", "s", "dash"),
        (None, "n", "uncached formula"),
    ]:
        row["cells"] = [{"address": "B2", "value": value, "type": valueType, "formula": "A1"}]
        assert cell_state(row, {"B"})[0] == status
    assert direction("due from ngas") == "agency balance"
    assert direction("income before subsidies extraordinary items") == "subtotal"


def test_unfamiliar_fund():
    sources = {
        "rows": [
            {
                "row": "1",
                "hidden": "0",
                "cells": [
                    {
                        "address": "G1",
                        "type": "s",
                        "value": "Statement of Financial Performance - Coastal Fund",
                    }
                ],
            }
        ]
    }
    assert context(sources)[:2] == ("performance", "unresolved")


def test_archive_fund_boundaries():
    transferRows = read(ARCHIVE / "transfer_rows.csv")
    stack = {
        row["cell"]: (row["scope"], row["amount"])
        for row in transferRows
        if row["town"] == "Santa Teresita"
        and row["year"] == "2018"
        and row["sheet"] == "Annex A.2-Performance Per Fund"
        and row["direction"] == "out"
        and row["period"] == "C"
    }
    assert stack == {
        "B29": ("general fund", "4393682.67"),
        "B65": ("special education fund", "0.00"),
        "B101": ("trust fund", "0.00"),
    }
    allSheets = read(ARCHIVE / "transfer_sheets.csv")
    assert {(sheet["file"], sheet["sheet"]) for sheet in allSheets} == {
        (sheet["file"], sheet["sheet"]) for sheet in read(ARCHIVE / "sheets.csv")
    }
    assert all(sheet["kind"] != "fs_workbook" or not sheet["related_statement"] for sheet in allSheets)


@pytest.mark.parametrize(
    "town,year,page,income,expense,result,residual",
    [
        ("Aparri", 2016, 2, "180564851.93", "119976852.71", "one leg matches", "-42000.00"),
        ("Tuguegarao City", 2016, 1, "772974071.61", "522806566.73", "unexplained difference", "-10.00"),
        (
            "Santa Teresita",
            2018,
            2,
            "97283857.71",
            "79932426.03",
            "verified directional arithmetic",
            "0.00",
        ),
        ("Lal-Lo", 2020, 2, "361257495.59", "312339842.66", "verified directional arithmetic", "0.00"),
        ("Alcala", 2021, 3, "202265833.31", "164285056.11", "verified net arithmetic", "0.00"),
        ("Baggao", 2021, 2, "417659631.01", "316430551.30", "verified directional arithmetic", "0.00"),
        ("Ballesteros", 2023, 1, "164285288.91", "156202813.88", "conflicting figures", "0.00"),
    ],
)
def test_reviewed_sources(town, year, page, income, expense, result, residual):
    row = next(
        row
        for row in read(ARCHIVE / "reconciliation.csv")
        if row["town"] == town and int(row["year"]) == year and row["period"] == "C"
    )
    assert row["revenue_page"] == row["expenses_page"] == str(page)
    assert (row["pdf_revenue"], row["pdf_expenses"], row["result"], row["expense_residual"]) == (
        income,
        expense,
        result,
        residual,
    )


def test_reconciliation_denominators():
    rows = read(ARCHIVE / "reconciliation.csv")
    assert len(rows) == 2 * len(read(ARCHIVE / "reports.csv"))
    assert len(read(ARCHIVE / "gap_review.csv")) == sum(
        row["comparison"] == "document difference" for row in read(ARCHIVE / "evidence.csv")
    )
    for row in rows:
        if row["result"].startswith("verified"):
            assert row["scope"] == "consolidated"
            assert all(
                Decimal(row[field]) == 0
                for field in ("revenue_residual", "expense_residual", "workbook_residual", "pdf_residual")
            )
    checks = read(ARCHIVE / "transfer_checks.csv")
    assert checks and all(check["match"] == "True" for check in checks)
