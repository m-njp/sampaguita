import pytest

from sampaguita.accounting import tableSlips
from sampaguita.reports.builders import tracedFindings

LINES = (("Salaries", 500, 410), ("Supplies", 320, 275), ("Repairs", 140, 165), ("Travel", 75, 60))


def sheet_of(rows, formulas=None):
    formulas = formulas or {}
    lines = [dict(row="1", cells=[dict(address=f"{column}1", type="s", value=name) for column, name in zip("ABCDE", ("Line", "Budget", "Spent", "Left", "Note"), strict=True)])]
    for place, (label, *amounts) in enumerate(rows, 2):
        cells = [dict(address=f"A{place}", type="s", value=label)]
        for column, amount in zip("BCD", amounts, strict=False):
            address = f"{column}{place}"
            cells.append(dict(address=address, type="n", value=str(amount)) | (dict(formula=formulas[address]) if address in formulas else {}))
        lines.append(dict(row=str(place), cells=cells))
    return dict(sheet="Annex", rows=lines, merges=[])


def proven(sheet):
    return [item for item in tableSlips.slips(sheet) if item["cause"] in tableSlips.PROVEN]


def test_a_correct_table_has_no_slips():
    assert proven(sheet_of([*LINES, ("Total", 1035, 910)])) == []


@pytest.mark.parametrize(
    ("printed", "cause", "label"),
    [(635, tableSlips.LEFT_OUT, "Supplies"), (1185, tableSlips.TWICE, "Supplies"), (901, tableSlips.SWAPPED, "Total")],
)
def test_the_cause_of_a_wrong_total_is_named(printed, cause, label):
    [item] = proven(sheet_of([*LINES, ("Total", 1035, printed)]))
    assert (item["cell"], item["cause"], item["places"][0]["label"]) == ("C6", cause, label)


@pytest.mark.parametrize(("printed", "cause"), [(320, tableSlips.FULL), (0, tableSlips.ZERO), (595, tableSlips.ADDED)])
def test_the_cause_of_a_wrong_balance_is_named(printed, cause):
    rows = [(f"Office {place}", 100 * place, 30 * place, 70 * place) for place in range(1, 12)]
    [item] = proven(sheet_of([*rows, ("Supplies", 320, 275, printed)]))
    assert (item["cell"], item["cause"]) == ("D13", cause)


def test_a_balance_that_goes_on_in_the_next_line_is_not_a_slip():
    rows = [(f"Office {place}", 100 * place, 30 * place, 70 * place) for place in range(1, 12)]
    sheet = sheet_of([*rows, ("Roads", 320, 20, 0)])
    sheet["rows"].append(dict(row="14", cells=[dict(address="A14", type="s", value="Moved to the Trust Fund"), dict(address="C14", type="n", value="300")]))
    assert proven(sheet) == []


def test_workings_beside_the_table_are_not_checked():
    sheet = sheet_of([*LINES, ("Total", 1035, 635)])
    sheet["rows"][0]["cells"] = [cell for cell in sheet["rows"][0]["cells"] if cell["address"] != "C1"]
    sheet["rows"].append(dict(row="9", cells=[dict(address="C8", type="s", value="n"), dict(address="C9", type="e", value="#REF!")]))
    assert proven(sheet) == []


def test_columns_are_named_by_their_headings():
    rows = [(f"Office {place}", 100 * place, 30 * place, 70 * place) for place in range(1, 12)]
    [item] = proven(sheet_of([*rows, ("Supplies", 320, 275, 595)]))
    assert [part["label"] for part in item["parts"]] == ["Budget", "Spent"]
    assert tracedFindings.slip_words(item) == "The balance adds Spent instead of subtracting it."


def test_a_surplus_line_is_not_a_total():
    assert proven(sheet_of([*LINES, ("Surplus for the Period", 1035, 635)], dict(B6="SUM(B2:B5)"))) == []


def test_a_slip_found_by_hand_is_not_shown_twice():
    [item] = proven(sheet_of([(name, first * 1000, second * 1000) for name, first, second in LINES] + [("Total", 1_035_000, 635_000)]))
    workbook = dict(file="a.xlsx", slips=[item])
    [found] = tracedFindings.table_slips([workbook], frozenset())
    assert found["words"] == "The total leaves out Supplies, ₱275,000.00 in C3." and found["gap"] == -275_000
    assert tracedFindings.table_slips([workbook], frozenset({("Annex", "C6")})) == []
