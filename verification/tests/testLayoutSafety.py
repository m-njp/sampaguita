"""New layouts must be read correctly or left blank; a wrong unit, fund, column or year is never accepted silently."""

from copy import deepcopy

import pytest
from testModel import SAMPLE_WORKBOOK, position, raw_of

from sampaguita.accounting import workbookPipeline
from sampaguita.accounting.accountSolver import TIER1, TIER1_UNSCOPED
from sampaguita.core.shared import scaled
from sampaguita.model.classNames import EXPANDED
from sampaguita.readers import statementColumns
from sampaguita.structure.workbookPanels import structure

UNIT_NOTES = (
    "(Amounts in '000)",
    "(Amounts in ’000s)",
    "(000 omitted)",
    "(000's omitted)",
    "(In Thousands)",
    "(in thousand pesos)",
    "Expressed in Millions of Pesos",
    "(P'000)",
    "(P000)",
    "(₱000)",
)
PLAIN_AMOUNTS = (
    "Amounts in Philippine Pesos",
    "(In Philippine Pesos)",
    "Total 5,000 and 12,000,000",
    "P5,000.00",
    "Ordinance No. 2024-000",
    "a loan of 1 000 000",
    "Barangay 000123",
)


def with_title(sheet, title, tab=None):
    changed = deepcopy(sheet)
    changed["rows"][1]["cells"][0]["value"] = title
    if tab:
        changed["sheet"] = tab
    return changed


def with_headers(sheet, current, prior, extra=()):
    """Replace the two year headings; extra puts words such as Budget in the row above them."""
    changed = deepcopy(sheet)
    headerRow = changed["rows"][4]
    for cell in headerRow["cells"]:
        if cell["value"] in ("2024", "2023"):
            cell["value"] = current if cell["value"] == "2024" else prior
    if extra:
        changed["rows"][3]["cells"] = [
            dict(address=f"{column}4", type="s", value=word) for column, word in zip("CD", extra, strict=True)
        ]
    return changed


def read(sheet):
    """(expanded answers, statement figures) read by both the cascade and the older column resolver."""
    sheets = [sheet]
    base = workbookPipeline.baseline(SAMPLE_WORKBOOK, sheets, raw_of(sheets), 2024)
    blocks, _ = structure(SAMPLE_WORKBOOK, sheets, 2024)
    decided = workbookPipeline.extract(
        SAMPLE_WORKBOOK, blocks, base, raw_of(sheets), ("alias", "pattern"), EXPANDED
    )
    return workbookPipeline.expanded(SAMPLE_WORKBOOK, decided), blocks


def accepted(answers, year=None):
    return {
        slot: answer["value"]
        for slot, answer in answers.items()
        if answer.get("checked") and (year is None or slot.endswith(f"/{year}"))
    }


@pytest.mark.parametrize("note", UNIT_NOTES)
def test_unit_notes_are_recognised(note):
    assert scaled(note)


@pytest.mark.parametrize("text", PLAIN_AMOUNTS)
def test_ordinary_amounts_are_not_units(text):
    assert not scaled(text)


@pytest.mark.parametrize("note", UNIT_NOTES)
def test_figures_in_other_units_are_left_blank(note):
    answers, _ = read(with_title(position(), f"STATEMENT OF FINANCIAL POSITION {note}"))
    assert accepted(answers) == {}


@pytest.mark.parametrize("title", ["- GF", "(SEF)", "TF", "- General Fund", "- GF and SEF", "- GF as at December 31, 2024 Note GF SEF TF"])
def test_one_fund_is_not_read_as_the_whole_town(title):
    answers, blocks = read(with_title(position(), f"STATEMENT OF FINANCIAL POSITION {title}"))
    assert accepted(answers) == {}
    assert blocks[0]["role"] == "individual fund"


def test_one_fund_named_only_on_the_tab_is_not_read_as_the_whole_town():
    answers, _ = read(with_title(position(), "STATEMENT OF FINANCIAL POSITION", tab="SFP GF"))
    assert accepted(answers) == {}


@pytest.mark.parametrize("title", ["CONSOLIDATED STATEMENT OF FINANCIAL POSITION GF SEF TF", "STATEMENT OF FINANCIAL POSITION - ALL FUNDS", "STATEMENT OF FINANCIAL POSITION Total General SEF Trust"])
def test_whole_town_statements_stay_accepted_and_proven(title):
    answers, _ = read(with_title(position(), title))
    assert accepted(answers)["T1/assets/2024"] == "9024.00"
    assert answers["T1/assets/2024"]["evidence"] == TIER1


def test_unstated_coverage_is_kept_but_not_called_proven():
    answers, blocks = read(position())
    assert accepted(answers)["T1/assets/2024"] == "9024.00"
    assert answers["T1/assets/2024"]["evidence"] == TIER1_UNSCOPED
    assert blocks[0]["scope"] == "scope not stated"


def test_budget_column_is_not_read_as_a_year():
    answers, _ = read(with_headers(position(), "2024", "2023", ("Budget", "Actual")))
    assert accepted(answers) == {}
    assert answers["T1/assets/2024"]["reason"] == "column_meaning_conflict"


def test_actual_column_is_still_read_when_only_the_other_year_is_a_budget():
    answers, _ = read(with_headers(position(), "2024", "2023", ("Actual", "Final Budget")))
    assert accepted(answers, 2024)["T1/assets/2024"] == "9024.00"
    assert accepted(answers, 2023) == {}


def test_both_columns_actual_are_read():
    answers, _ = read(with_headers(position(), "2024", "2023", ("Actual", "Actual")))
    assert accepted(answers)["T1/assets/2023"] == "7723.00"


@pytest.mark.parametrize(
    "current,prior",
    [("This Year", "Last Year"), ("Current Year", "Prior Year"), ("This Year", "Last Year (as restated)"), ("31 December 2024", "31 December 2023")],
)
def test_worded_year_headings_are_read_when_the_title_prints_the_year(current, prior):
    answers, _ = read(with_headers(position(), current, prior))
    assert accepted(answers)["T1/assets/2024"] == "9024.00"
    assert accepted(answers)["T1/assets/2023"] == "7723.00"


def test_worded_year_headings_are_left_blank_without_a_printed_year():
    sheet = with_headers(position(), "This Year", "Last Year")
    sheet["rows"][2]["cells"] = []
    answers, _ = read(sheet)
    assert accepted(answers) == {}


def test_worded_year_headings_are_left_blank_when_the_title_prints_another_year():
    sheet = with_headers(position(), "This Year", "Last Year")
    sheet["rows"][2]["cells"][0]["value"] = "As at December 31, 2022"
    answers, _ = read(sheet)
    assert accepted(answers) == {}


def test_older_reader_agrees_on_fund_and_budget_sheets():
    fund = with_title(position(), "STATEMENT OF FINANCIAL POSITION - GF")
    assert statementColumns.role(fund | dict(kind="fs_workbook")) == "individual fund"
    budget = with_headers(position(), "2024", "2023", ("Budget", "Actual")) | dict(report_year=2024)
    assert statementColumns.resolve(budget, 2024) == (set(), "column meaning conflict")
