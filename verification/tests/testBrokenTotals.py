"""Totals that do not add up are reported with every figure that could settle them, and clean sheets stay silent."""

import json
import re
from decimal import Decimal

import openpyxl
import pytest
from testModel import SAMPLE_WORKBOOK, extract, performance, position
from testModel import sheet as make_sheet

from sampaguita.accounting.brokenTotals import RECORDS, broken_totals, hint
from sampaguita.accounting.yearContinuity import exchanged_years
from sampaguita.core.shared import DATA
from sampaguita.reports.builders.brokenTotalCards import KIND, cards
from sampaguita.structure.workbookPanels import structure

FORBIDDEN = ("corrupt", "fraud", "stolen", "illegal", "—", "–", "·")


def changed(sheet, address, value):
    for row in sheet["rows"]:
        for cell in row["cells"]:
            if cell["address"] == address:
                cell["value"] = str(value)
                return sheet
    raise AssertionError(address)


def address_of(sheet, caption, column="C", nth=0):
    rows = [row for row in sheet["rows"] if row["cells"] and row["cells"][0]["value"] == caption]
    return next(cell["address"] for cell in rows[nth]["cells"] if cell["address"].startswith(column))


def found(sheet):
    return broken_totals(structure(SAMPLE_WORKBOOK, [sheet], 2024)[0])


def suspects(record):
    return {reading["cell"] for group in record["candidates"] for reading in group}


@pytest.mark.parametrize("sheet", [position(), performance()])
def test_statements_that_add_up_are_silent(sheet):
    assert found(sheet) == []


def test_swapped_digits_in_a_line_are_reported_with_the_line_listed():
    sheet = position()
    cell = address_of(sheet, "Inventories")
    (record,) = found(changed(sheet, cell, 30.00))
    assert record["year"] == 2024 and abs(record["failed"][0]["gap"]) == Decimal("270.00")
    assert cell in suspects(record)


def test_a_wrong_total_that_breaks_two_equations_is_one_record():
    sheet = position()
    cell = address_of(sheet, "Total Current Assets")
    (record,) = found(changed(sheet, cell, 3342.00))
    assert len(record["failed"]) > 1
    assert suspects(record) == {cell}
    assert record["candidates"][0][0]["settles"] == Decimal("3324.00")
    assert record["candidates"][0][0]["hint"] == "two neighbouring digits swapped"


def test_a_deduction_total_printed_as_a_negative_is_not_an_alarm():
    sheet = performance()
    cell = address_of(sheet, "Total Current Operating Expenses")
    assert found(changed(sheet, cell, -3500.00)) == []


def cash_flow(loans=0.00):
    """Last year the loans were zero, so total outflows and net investing cancel out to exactly that zero."""
    return make_sheet(
        "SCF",
        [
            ["MUNICIPALITY OF SAMPLE"],
            ["STATEMENT OF CASH FLOWS"],
            ["For the Year Ended December 31, 2024"],
            [],
            ["", "Note", "2024", "2023"],
            ["Cash Flows from Investing Activities"],
            ["Cash Outflows"],
            ["Purchase of Property, Plant and Equipment", "", 500.00, 400.00],
            ["Purchase of Intangible Assets", "", 70.00, 30.00],
            ["Total Cash Outflows", "", 570.00, 430.00],
            ["Net Cash Flows from Investing Activities", "", -570.00, -430.00],
            ["Cash Flows from Financing Activities"],
            ["Proceeds from Loans", "", loans, 0.00],
        ],
    )


def equity(opening=6000.00, errors=24.00, misplaced=""):
    return make_sheet(
        "SCNAE",
        [
            ["MUNICIPALITY OF SAMPLE"],
            ["STATEMENT OF CHANGES IN NET ASSETS/EQUITY"],
            ["For the Year Ended December 31, 2024"],
            [],
            ["", "", "2024", "2023"],
            ["Balance at January 1", "", opening, 5000.00],
            ["Prior Period Errors", misplaced, errors, 3.00],
            ["Other Adjustments", "", 10.00, 7.00],
            ["Restated Balance", "", 6034.00, 5010.00],
        ],
    )


def test_lines_that_cancel_out_prove_no_group():
    assert found(cash_flow()) == []
    assert found(cash_flow(loans=250.00)) == []


def test_cash_flow_and_equity_totals_are_checked():
    (record,) = found(changed(cash_flow(), "C8", 50.00))
    assert record["role"] == "cashflow" and "C8" in suspects(record)
    assert found(equity()) == []
    (record,) = found(equity(opening=6900.00))
    assert record["role"] == "changes" and record["failed"][0]["gap"] == Decimal("-900.00")


def test_an_amount_typed_beside_its_column_is_no_alarm_only_when_it_closes_the_gap():
    assert found(equity(opening=4700.00, errors="", misplaced=1324.00)) == []
    assert len(found(equity(opening=4700.00, errors="", misplaced=2500.00))) == 1
    assert len(found(equity(opening=4700.00, errors=""))) == 1


@pytest.mark.parametrize("opening", [0.00, ""])
def test_an_opening_balance_that_was_empty_last_year_still_belongs_to_the_total(opening):
    sheet = make_sheet(
        "SCNAE",
        [
            ["MUNICIPALITY OF SAMPLE"],
            ["STATEMENT OF CHANGES IN NET ASSETS/EQUITY"],
            ["For the Year Ended December 31, 2024"],
            [],
            ["", "", "2024", "2023"],
            ["Balance at January 1", "", 6000.00, opening],
            ["Add (Deduct):"],
            ["Surplus for the Period", "", 2400.00, 5900.00],
            ["Other Adjustments", "", 100.00, 100.00],
            ["Balance at December 31", "", 8500.00, 6000.00],
        ],
    )
    assert found(sheet) == []
    assert len(found(changed(sheet, "C10", 8600.00))) == 1


@pytest.mark.parametrize(
    "value,corrected,words",
    [
        ("1234.00", "1324.00", "two neighbouring digits swapped"),
        ("1234.00", "1239.00", "one digit different"),
        ("50.00", "-50.00", "opposite sign"),
        ("1234.00", "5678.00", ""),
    ],
)
def test_hints_are_exact(value, corrected, words):
    assert hint(Decimal(value), Decimal(corrected)) == words


def test_blank_figures_keep_the_equation_that_failed():
    sheet = position()
    _, decided = extract([changed(sheet, address_of(sheet, "TOTAL ASSETS"), 9999.00)])
    assert decided["assets", 2024]["cell"] == ""
    assert any(Decimal(item["residual"]) for item in decided["assets", 2024]["failed_equations"])


def test_exchanged_year_columns_need_two_agreeing_accounts():
    previous = {"assets": {2023: 100, 2022: 90}, "liabilities": {2023: 40, 2022: 35}}
    swapped = {"assets": {2024: 100, 2023: 120}, "liabilities": {2024: 40, 2023: 50}}
    correct = {"assets": {2024: 120, 2023: 100}, "liabilities": {2024: 50, 2023: 40}}
    assert exchanged_years(previous, swapped, 2024) == ["assets", "liabilities"]
    assert exchanged_years(previous, correct, 2024) == []
    assert exchanged_years(previous, {"assets": swapped["assets"]}, 2024) == []


def typed(value):
    """An amount as the workbook holds it. Some towns type it as text, with a peso sign and commas."""
    return Decimal(re.sub(r"[P\s,]", "", value) if isinstance(value, str) else str(value))


def test_recorded_figures_match_the_source_workbooks():
    for record in json.loads(RECORDS.read_text(encoding="utf8"))["broken"]:
        assert record["region"] == "Cagayan"
        sheet = openpyxl.load_workbook(DATA / record["file"], data_only=True)[record["sheet"]]
        for item in record["failed"]:
            read = {part["cell"]: typed(sheet[part["cell"]].value) for part in (item["total"], *item["parts"])}
            assert all(abs(read[part["cell"]] - Decimal(part["value"])) < Decimal("0.01") for part in (item["total"], *item["parts"]))
            gap = read[item["total"]["cell"]] - sum(read[part["cell"]] for part in item["parts"])
            assert abs(gap - Decimal(item["gap"])) < Decimal("0.01")


def test_cards_are_plain_sourced_and_never_accuse():
    shown = cards()
    assert len({(card["town"], card["year"], card["title"]) for card in shown}) == len(shown) > 0
    for card in shown:
        assert card["kind"] == KIND and card["status"] == "Unresolved" and card["sources"]
        words = " ".join([card["title"], card["proven"], card["reason"], card["open"]]).lower()
        assert not any(word in words for word in FORBIDDEN)
        assert "needs explanation" in words
