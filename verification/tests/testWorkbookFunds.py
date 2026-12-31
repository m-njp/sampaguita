"""Workbook screens: raw source checks and small adversarial statements."""

from decimal import Decimal
from zipfile import ZipFile

import pytest

from sampaguita.accounting import drrmfScreen, interfundReciprocals
from sampaguita.core.shared import DATA, read, sha
from sampaguita.readers.worksheetDecoder import sheets as decode


def statement(fund, entries, title="Position", years=(2024, 2023)):
    def row(rowNumber, label, values):
        cells = [{"address": f"A{rowNumber}", "type": "s", "value": label}]
        for column, value in zip("BC", values):
            if value is not None:
                cells.append({"address": f"{column}{rowNumber}", "type": "n", "value": str(value)})
        return {"row": str(rowNumber), "hidden": "0", "cells": cells}

    return {
        "file": "example.xlsx",
        "sha256": "c" * 64,
        "sheet": fund,
        "state": "visible",
        "town": "Test",
        "report_year": 2024,
        "rows": [row(1, f"Statement of Financial {title} - {fund}", ()), row(2, "Particulars", years)]
        + [row(position, label, (value, 9999)) for position, (label, value) in enumerate(entries, 3)],
    }


@pytest.mark.parametrize(
    "value, status",
    [
        ("20.05", "WITHIN_TOLERANCE"),
        ("19.95", "WITHIN_TOLERANCE"),
        ("20.051", "IMBALANCE"),
        ("19.949", "IMBALANCE"),
    ],
)
def test_boundary_and_consolidated_precedence(value, status):
    entries = [("1-03-04-050", value), ("2-03-01-010", 20)]
    results = list(interfundReciprocals.reconcile([statement("GF", entries), statement("Consolidated", entries)]))
    fund, total = results
    assert fund["status"] == ("NET_POSITION" if status == "IMBALANCE" else status)
    assert total["status"] == status and total["basis"] == "published"
    assert total["residual"] == Decimal(value) - Decimal(20)


def test_missing_is_distinct_from_zero_and_published_single_side_is_retained():
    sheet = statement("Consolidated", [("Due from Other Funds", 0), ("Due to Other Funds", None)])
    (result,) = interfundReciprocals.reconcile([sheet])
    assert result["status"] == "INCOMPLETE" and result["residual"] is None
    assert result["due_from"] == 0 and result["gaps"] == {"due_to": "BLANK"}
    assert result["evidence"][0]["cell"] == "B3"


def test_fund_sums_deduplicate_and_reject_conflicts():
    def general_fund(value):
        return statement("GF", [("Due from Other Funds", value), ("Due to Other Funds", 10)])

    singleFund = general_fund(11)
    hidden = general_fund(12) | {"state": "hidden"}
    total = list(interfundReciprocals.reconcile([singleFund, hidden, general_fund(11)]))[-1]
    assert total["status"] == "PARTIAL_IMBALANCE" and total["residual"] == 1
    conflict = list(interfundReciprocals.reconcile([singleFund, general_fund(12)]))[-1]
    assert conflict["status"] == "CONFLICT" and conflict["residual"] is None


def test_drrmf_uses_signed_current_values_and_handles_unresolved_headers():
    def sender(value, years=(2024, 2023)):
        return statement(
            "GF", [("Transfers of Unspent CY DRRM funds to TFs", value)], "Performance", years
        )

    closing = statement("TF", [("Trust Liabilities - DRRMF", 0)])
    for value, status in [(0, "NO_SHORTFALL"), (-100, "NO_SHORTFALL"), ("0.01", "CLOSING_BELOW_SENDER")]:
        (result,) = drrmfScreen.reconcile([closing, sender(value)])
        assert result["status"] == status and result["residual"] == Decimal(value)
    for years in [(2024, 2024), (2023, 2022)]:
        (result,) = drrmfScreen.reconcile([closing, sender(1, years)])
        assert result["sender_state"] == "HELD_SCOPE" and result["residual"] is None


def test_competing_labels_do_not_become_transfers():
    assert (
        drrmfScreen.account("financial performance", "transfers for project equity share 5-02-15-010")
        is None
    )
    assert interfundReciprocals.account("financial position", "due to other funds 1-03-04-050") is None
    assert interfundReciprocals.account("financial position", "due from other lgu 1-03-04-050") is None


def raw_statements(town, year):
    for book in read(DATA / "financial-statements/index.csv"):
        if (book["municipality"], int(book["report_year"])) != (town, year):
            continue
        path = DATA / book["file"]
        assert sha(path) == book["sha256"]
        with ZipFile(path) as archive:
            for sheet in decode(archive):
                yield sheet | {
                    "town": town,
                    "report_year": year,
                    "file": book["file"],
                    "sha256": book["sha256"],
                }


@pytest.mark.parametrize(
    "town,year,status,residual,cells",
    [
        ("Enrile", 2022, "IMBALANCE", "1963243.10", ["F88", "F461"]),
        ("Enrile", 2024, "IMBALANCE", "907513.90", ["F24", "F169"]),
        ("Iguig", 2025, "PARTIAL_IMBALANCE", "8921882.43", ["F37", "F201", "F79", "F83"]),
        ("Pamplona", 2014, "PARTIAL_WITHIN_TOLERANCE", "0.00", ["I30", "I56", "I20", "I53"]),
    ],
)
def test_reciprocal_source(town, year, status, residual, cells):
    result = list(interfundReciprocals.reconcile(raw_statements(town, year)))[-1]
    assert result["fund"] == "CONSOLIDATED" and result["status"] == status
    assert round(result["residual"], 2) == Decimal(residual)
    assert [evidence["cell"] for evidence in result["evidence"]] == cells
    assert all(evidence["sheet"] and len(evidence["sha256"]) == 64 for evidence in result["evidence"])


@pytest.mark.parametrize(
    "town,year,sender,closing,shortfall",
    [
        ("Solana", 2018, ("B-1", "I227"), ("A-3", "I232"), "225928.87"),
        ("Solana", 2019, ("B1", "F128"), ("A3", "F44"), "3154132.59"),
        ("Rizal", 2023, ("Annex B-1", "G132"), ("Annex A-3", "G44"), "333076.22"),
    ],
)
def test_drrmf_source(town, year, sender, closing, shortfall):
    (result,) = drrmfScreen.reconcile(raw_statements(town, year))
    assert result["status"] == "CLOSING_BELOW_SENDER"
    assert round(result["residual"], 2) == Decimal(shortfall)
    assert {evidence["role"]: (evidence["sheet"], evidence["cell"]) for evidence in result["evidence"]} == {
        "sender": sender,
        "closing": closing,
    }


def test_a_subtotal_in_the_same_row_cannot_replace_the_detail():
    (result,) = drrmfScreen.reconcile(raw_statements("Solana", 2015))
    assert result["closing_state"] == "AMBIGUOUS" and result["residual"] is None
