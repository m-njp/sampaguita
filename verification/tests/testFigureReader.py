"""Every printed figure keeps its line, year, fund and meaning."""

from sampaguita.facts.figureReader import plain, read_sheet
from sampaguita.facts.figureStore import really_scaled


def sheet_of(rows, name="Sheet1", merges=()):
    out = []
    for rowNumber, cells in enumerate(rows, 1):
        out.append(
            dict(
                row=str(rowNumber),
                hidden="0",
                cells=[
                    dict(address=f"{column}{rowNumber}", type="n" if isinstance(value, (int, float)) else "s", value=str(value))
                    for column, value in cells.items()
                ],
            )
        )
    return dict(sheet=name, state="visible", rows=out, merges=list(merges))


def found(sheet, **wanted):
    _, figures = read_sheet(sheet, 2022)
    return [figure["amount"] for figure in figures if all(figure[name] == value for name, value in wanted.items())]


def test_budget_columns_are_told_apart():
    sheet = sheet_of(
        [
            {"A": "Statement of Comparison of Budget and Actual Amounts"},
            {"A": "For the Year Ended December 31, 2022"},
            {"B": "Budgeted Amounts", "D": "Difference Original and Final", "E": "Actual Amounts", "F": "Difference Final Budget and Actual"},
            {"B": "Original", "C": "Final"},
            {"A": "Expenditures"},
            {"A": "Personnel Services", "B": 100000, "C": 120000, "D": 20000, "E": 150000, "F": -30000},
        ],
        merges=["B3:C3"],
    )
    assert read_sheet(sheet, 2022)[0]["statement"] == "budget"
    assert [found(sheet, measure=name) for name in ("original", "final", "actual")] == [["100000.00"], ["120000.00"], ["150000.00"]]
    assert found(sheet, measure="difference") == ["20000.00", "-30000.00"]
    assert {figure["element"] for figure in read_sheet(sheet, 2022)[1]} == {"expenses"}


def test_years_and_note_numbers():
    sheet = sheet_of(
        [
            {"A": "Consolidated Statement of Financial Position"},
            {"B": "Note", "C": 2022, "D": "2021 (As Restated)"},
            {"A": "Cash and Cash Equivalents (Note 5)", "B": 5, "C": 5000.5, "D": 4000},
            {"A": "Total Assets", "C": 9000, "D": 8000},
        ]
    )
    assert found(sheet, line="cash and cash equivalents", year=2022) == ["5000.50"]
    assert found(sheet, line="total assets", year=2021) == ["8000.00"]
    assert len(read_sheet(sheet, 2022)[1]) == 4


def test_a_column_of_dates_is_not_money():
    rows = [{"A": f"Employee {letter}", "B": 42000 + day, "C": 41000 + day * 100.5} for day, letter in enumerate("PQRS")]
    _, figures = read_sheet(sheet_of([{"A": "Schedule of Cash Advances"}, *rows]), 2022)
    assert {figure["cell"][0] for figure in figures} == {"C"}


def test_fund_columns_and_later_headings_replace_earlier_ones():
    sheet = sheet_of(
        [
            {"A": "Statement of Financial Performance By Fund"},
            {"B": "General Fund", "C": "Special Education Fund", "D": "Trust Fund"},
            {"A": "Tax Revenue", "B": 1000, "C": 200, "D": 30},
            {"B": 2022, "C": 2021},
            {"A": "Other Income", "B": 700, "C": 600},
        ]
    )
    assert [found(sheet, line="tax revenue", fund=fund) for fund in ("gf", "sef", "tf")] == [["1000.00"], ["200.00"], ["30.00"]]
    assert found(sheet, line="other income", year=2021) == ["600.00"]


def test_repeated_labels_take_the_name_of_their_heading():
    sheet = sheet_of(
        [
            {"A": "Status of Appropriations, Allotments and Obligations 2022"},
            {"B": "Appropriation", "C": "Obligations"},
            {"A": "Mayor's Office"},
            {"A": "Personal Services", "B": 5000, "C": 4000},
            {"A": "Treasurer's Office"},
            {"A": "Personal Services", "B": 3000, "C": 2500},
        ]
    )
    assert found(sheet, line="treasurer s office > personal services", measure="obligation") == ["2500.00"]


def test_a_bare_total_is_not_compared():
    sheet = sheet_of([{"A": "Statement of Financial Performance"}, {"A": "Total", "B": 5000}, {"A": "Total Revenue", "B": 7000}])
    assert found(sheet, repeated=True) == ["5000.00"]


def test_labels_lose_only_what_carries_no_meaning():
    assert plain("1. Share from the National Internal Revenue Taxes (IRA)") == plain("a.  Share from the National Internal Revenue Taxes (IRA)")
    assert plain("Less: Personnel Services (Note 14)") == "personnel services"
    assert plain("Maintenance & Other Operating Expenses") == "maintenance and other operating expenses"


def test_dates_and_check_numbers_are_not_amounts():
    sheet = sheet_of(
        [
            {"A": "Schedule of Payables 2022"},
            {"A": "Payee", "B": "Date", "C": "Check No.", "D": "Amount"},
            {"A": "Supplier One", "B": 44562, "C": 1023456, "D": 25000.75},
        ]
    )
    assert found(sheet) == ["25000.75"]


def test_round_amounts_are_not_account_codes_and_titles_do_not_name_columns():
    sheet = sheet_of(
        [
            {"A": "Statement of Comparison of Budget and Actual Amounts"},
            {"A": "Particulars", "B": "Budgeted Amounts", "D": "Actual Amounts"},
            {"B": "Original", "C": "Final"},
            {"A": "Tax Revenue - Property", "B": 1000000, "C": 1500000, "D": 1771335.95},
        ],
        merges=["A1:C1", "B2:C2"],
    )
    assert [found(sheet, measure=name) for name in ("original", "final", "actual")] == [["1000000.00"], ["1500000.00"], ["1771335.95"]]


def test_a_thousands_heading_above_full_amounts_is_noticed():
    rows = [{"A": "Statement of Cash Flows (In thousands of Pesos)"}] + [{"A": f"Line {letter * 3}", "B": 20000.25 + place} for place, letter in enumerate("abcd")]
    plainRows = [{"A": "Statement of Financial Performance"}, *rows[1:]]
    both = really_scaled([read_sheet(sheet_of(rows), 2022), read_sheet(sheet_of(plainRows), 2022)])
    alone = really_scaled([read_sheet(sheet_of(rows), 2022)])
    assert [both[0][0]["scaled"], alone[0][0]["scaled"]] == [False, True]


def test_a_total_beside_the_funds_is_the_whole_town():
    sheet = sheet_of(
        [
            {"A": "Statement of Changes in Net Assets/Equity"},
            {"B": "General", "C": "Special Education Fund", "D": "Trust Fund", "E": "Total"},
            {"B": 2022, "C": 2022, "D": 2022, "E": 2022},
            {"A": "Balance at January 1", "B": 9000, "C": 800, "D": 70, "E": 9870},
        ]
    )
    about, figures = read_sheet(sheet, 2022)
    assert about["fund"] == "all"
    assert {figure["fund"]: figure["amount"] for figure in figures} == {"gf": "9000.00", "sef": "800.00", "tf": "70.00", "all": "9870.00"}
    assert not any(figure["aside"] for figure in figures)


def test_a_title_that_ends_in_a_fund_means_that_fund():
    sheet = sheet_of([{"A": "Consolidated Statement of Financial Performance - General Fund"}, {"A": "Total Revenue", "B": 5000}])
    assert read_sheet(sheet, 2022)[0]["fund"] == "gf"


def test_headings_left_from_last_year_are_not_trusted():
    def aside(first, second):
        sheet = sheet_of([{"A": "Consolidated Statement of Cash Flows"}, {"B": first, "C": second}, {"A": "Other Receipts", "B": 5000, "C": 4000}])
        return [bool(figure["aside"]) for figure in read_sheet(sheet, 2022)[1]]

    assert aside(2022, 2021) == [False, False]
    assert aside(2021, 2020) == [True, True]
    assert aside(2021, 2021) == [True, True]


def test_columns_beside_the_table_are_marked():
    sheet = sheet_of(
        [
            {"A": "Statement of Financial Position"},
            {"A": "General Fund"},
            {"B": "Notes", "C": 2022, "D": 2021, "F": 2022, "G": "Trust Fund"},
            {"A": "Total Assets", "B": 5, "C": 5000.5, "D": 4000, "F": 777.25, "G": 60},
            {"A": "Total Liabilities", "B": 106, "C": 3000, "D": 2000.5, "F": 555.25, "G": 50},
        ]
    )
    figures = read_sheet(sheet, 2022)[1]
    assert {figure["cell"][0] for figure in figures if not figure["aside"]} == {"C", "D"}
    assert {figure["cell"][0] for figure in figures if figure["aside"]} == {"F", "G"}
