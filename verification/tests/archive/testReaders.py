from decimal import Decimal

import pytest

from sampaguita.core.shared import ARCHIVE, number, read
from sampaguita.readers.columnOrientation import decide, evidence
from sampaguita.readers.statementColumns import figures, resolve, role
from sampaguita.readers.tableLayout import choose, lines, parse


def test_shifted_headers_page_break_and_negative_change():
    carry = {}
    assert list(parse(["Particulars", "2023", "2024 Increase (Decrease)"], 2024, carry, 1, "text")) == []
    group = dict(
        parse(
            ["Net Income 0.00 12.00 12.00", "Total Revenues 85.00 70.00 (15.00)"], 2024, carry, 2, "text"
        )
    )
    assert list(group) == ["revenue"]
    revenue = group["revenue"]
    assert (revenue["header_page"], revenue["page"], revenue["printed"], revenue["change"]) == (1, 2, "right", Decimal(-15))
    assert evidence(revenue, None, None) == ("right", "")
    assert decide("right", "right", "", False) == ("right", "as printed")


def test_geometry_and_split_digits():
    text = lines(
        [
            [370, 120, 400, "(5.00)"],
            [95, 120, 115, "Assets"],
            [270, 121, 300, "125.05"],
            [180, 119, 210, "120.05"],
        ]
    )
    assert text == ["Assets 120.05 125.05 (5.00)"]
    row = dict(
        parse(
            ["2024 2023", "Total Government", "Equity 10, 000.0", "4 9,000.0", "3 1,000.01"],
            2024,
            {},
            1,
            "text",
        )
    )["equity"]
    assert (row["left"], row["right"], row["change"]) == (Decimal("10000.04"), Decimal("9000.03"), Decimal("1000.01"))


def test_context_reset_and_incompatible_readers():
    rows = dict(
        parse(
            ["2024 2023", "Total Income 5.00 1.00 4.00", "Budget execution", "Expenses 5.00 3.00 2.00"],
            2024,
            {},
            1,
            "text",
        )
    )
    assert rows["expenses"]["printed"] == "absent"
    revenue = rows["revenue"]
    assert choose([revenue, revenue | {"right": Decimal(9)}])["extraction"] == "reader conflict"


@pytest.mark.parametrize(
    "line",
    [
        "Assets 8,000.00 6,000,00 2,000.00",
        "Income 118,321.925.45 101,019,566.04 17,302,359.41",
        "Net Income 150.00 100.00 50.00",
    ],
)
def test_malformed_or_unrelated_row(line):
    assert not list(parse(["2024 2023", line], 2024, {}, 1, "text"))


@pytest.mark.parametrize(
    "header,math,book,side",
    [
        ("left", "right", "right", ""),
        ("left", "right", "", ""),
        ("left", "left", "right", ""),
        ("invalid", "left", "left", ""),
        ("left", "", "", ""),
        ("right", "left", "right", "right"),
    ],
)
def test_no_unilateral_reversal(header, math, book, side):
    assert decide(header, math, book, False)[0] == side


def test_no_false_votes_from_zero():
    assert evidence({"left": "0", "right": "0", "change": "0"}, Decimal(0), Decimal(0)) == ("", "")
    assert number(None) is None and number({"type": "n", "value": "0"}) == 0


def sheet(*rows, merges=None):
    return {
        "report_year": "2024",
        "kind": "fs_workbook",
        "state": "visible",
        "sheet": "x",
        "sha256": "key",
        "merges": merges or [],
        "rows": [
            {
                "row": str(position),
                "hidden": "0",
                "cells": [
                    {"address": address, "value": str(value), "type": "s" if isinstance(value, str) else "n"}
                    for address, value in row.items()
                ],
            }
            for position, row in enumerate(rows, 1)
        ],
    }


def test_merged_header_with_total_and_duplicated_year_by_fund():
    workbookSheet = sheet(
        {"A1": "Consolidated Statement of Financial Position"},
        {"D2": 2024, "G2": 2023},
        {"D3": "Fund", "F3": "Total"},
        {"A4": "Total Assets", "D4": 1, "F4": 25, "G4": 20},
        {"A5": "Total Liabilities", "F5": 10, "G5": 9},
        merges=["D2:F2"],
    )
    assert resolve(workbookSheet, 2024) == ({"F"}, "fund total D2")
    assert dict(figures(workbookSheet, role(workbookSheet)))["key", "assets", "C"]["cell"] == "F4"
    assert resolve(sheet({"D1": 2024, "F1": 2024}), 2024) == (set(), "duplicate year")
    assert resolve(sheet({"D1": "F101", "F1": "All Funds"}, {"D2": 2024, "F2": 2024}), 2024) == (
        {"F"},
        "all funds F2",
    )


def test_sheet_context_and_uncached_formula():
    workbookSheet = sheet(
        {"A1": "Statement of financial performance"},
        {"E2": 2023, "H2": 2024},
        {"A3": "Total Income", "H3": 100, "E3": 10},
        {"A4": "Total Current Operating Expenses", "H4": 70, "E4": 5},
        {"A5": "Current Operating Expenses", "H5": 30, "E5": 5},
    )
    rows = dict(figures(workbookSheet, role(workbookSheet)))
    assert rows["key", "expenses", "C"]["cell"] == "H4"
    assert rows["key", "revenue", "B"]["cell"] == "E3"
    assert role(workbookSheet | {"kind": "annex_workbook"}) == "supplement"
    assert number({"value": None, "type": "n", "formula": "SUM(A1:A5)"}) is None


@pytest.fixture(scope="module")
def records():
    return {(row["town"], row["year"], row["line"]): row for row in read(ARCHIVE / "evidence.csv")}


def test_natural_gattaran_swap(records):
    for line, current, base, amount in [
        ("assets", "D20", "F20", "975296161.17"),
        ("liabilities", "D36", "F36", "177552821.05"),
        ("equity", "D39", "F39", "797743340.12"),
        ("revenue", "E14", "G14", "401727932.51"),
        ("expenses", "E21", "G21", "408270884.16"),
    ]:
        gattaran = records["Gattaran", "2024", line]
        assert gattaran["page"] == "2" and gattaran["printed"] == "left" and gattaran["current_side"] == "right"
        assert (gattaran["current_cell"], gattaran["prior_cell"], gattaran["current"]) == (current, base, amount)
        assert gattaran["prior"] == records["Gattaran", "2023", line]["current"]
        assert gattaran["arithmetic"] == "exact"
        assert Decimal(gattaran["prior_pdf_minus_book"]) == (Decimal("-.01") if line in ("assets", "liabilities") else 0)


def test_real_conflicts(records):
    assert records["Abulug", "2021", "assets"]["decision"] == "printed sign conflict"
    assert records["Santa Praxedes", "2020", "equity"]["decision"] == "invalid header reconstructed"
    assert records["Alcala", "2021", "expenses"]["current_pdf_minus_book"] == "4266001.12"
    assert records["Claveria", "2021", "expenses"]["prior_status"] == "duplicate year"
    assert records["Iguig", "2015", "assets"]["current_status"] == "check units"
    assert records["Alcala", "2016", "expenses"]["decision"] == "hold no pair"
    for line in ("assets", "liabilities", "equity", "revenue", "expenses"):
        assert records["Rizal", "2018", line]["prior"] == records["Rizal", "2017", line]["left"]


def test_complete_archive_and_controls(records):
    assert len(records) == 348 * 5
    assert len({row["sha256"] for row in read(ARCHIVE / "sheets.csv")}) == 520
    for file in ("pdf_controls", "book_controls"):
        cases = read(ARCHIVE / (file + ".csv"))
        assert {caseRecord["case"] for caseRecord in cases} >= {"reverse both", "reverse header", "reverse data"}
        assert {caseRecord["outcome"] for caseRecord in cases} == {"correct", "safe hold"}


def test_real_document_gap_survives_orientation(records):
    rows = [records["Lal-Lo", "2018", key] for key in ("assets", "liabilities", "equity")]
    assert [row["current_cell"] for row in rows] == ["D22", "D38", "D41"]
    assert all(row["decision"] == "as printed" and row["page"] == "2" for row in rows)
    assert [Decimal(row["current_pdf_minus_book"]) for row in rows] == [Decimal(-36800000), Decimal(0), Decimal(-36800000)]
    for field in ("current", "book_current"):
        assets, debts, equity = (Decimal(row[field]) for row in rows)
        assert assets == debts + equity


def test_formula_cache_requires_same_column_and_consistent_subtotals():
    workbookSheet = sheet(
        {"A1": "Statement of financial position"},
        {"D2": 2024, "F2": 2023},
        {"A3": "Total Current Assets", "D3": 50},
        {"A4": "Total Non-Current Assets", "D4": 70},
        {"D5": 120},
        {"A6": "Total Liabilities", "D6": 40},
        {"A7": "Government Equity", "D7": 80},
    )
    cell = workbookSheet["rows"][4]["cells"][0]
    for formula, total, expected in [("D3+D4", "120", "D5"), ("F3+F4", "120", ""), ("D3+D4", "121", "")]:
        cell.update(formula=formula, value=total)
        assert dict(figures(workbookSheet, role(workbookSheet)))["key", "assets", "C"]["cell"] == expected
