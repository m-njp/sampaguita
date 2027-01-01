"""Each clue appears where it was planted, and nowhere else."""

import random

from sampaguita.clues import contradictions, expectedAmounts, leads, propertyFlow
from sampaguita.clues.matchingFigures import strong
from sampaguita.clues.reportContents import Contents

TOWNS = [f"Town {letter}" for letter in "ABCDEFGHIJ"]
YEARS = range(2016, 2023)
SHARE = "share from national taxes"
RECEIVED = "receipt of national taxes"


def figure(town, reportYear, statement, line, amount, year=None, **changes):
    sheet = changes.pop("sheet", statement)
    return dict(
        province="Province",
        town=town,
        report_year=reportYear,
        file=f"{town}-{reportYear}.xlsx",
        kind="fs_workbook",
        sheet=sheet,
        sheet_id=f"{town} {reportYear} {sheet}",
        cell="B5",
        row=5,
        statement=statement,
        line=line,
        name=line,
        caption=line,
        heading="",
        element="",
        code="",
        fund="all",
        measure="amount",
        year=year or reportYear,
        year_printed=1,
        restated=0,
        hidden=0,
        repeated=0,
        aside=0,
        amount=float(amount),
    ) | changes


def ordinary_towns():
    """Ten towns that grow by about a tenth every year and print the same share on two statements."""
    chooser = random.Random(5)
    figures = []
    for position, town in enumerate(TOWNS):
        amount = 40_000_000.25 + 7_654_321 * position
        for year in YEARS:
            before, amount = amount, round(amount * chooser.uniform(1.08, 1.12), 2)
            for statement, line in (("performance", SHARE), ("cash", RECEIVED)):
                figures.append(figure(town, year, statement, line, amount))
                figures.append(figure(town, year, statement, line, before, year=year - 1))
    return figures


def pick(figures, **wanted):
    return next(item for item in figures if all(item[name] == value for name, value in wanted.items()))


def test_ordinary_towns_raise_nothing():
    contents = Contents(ordinary_towns())
    assert all(record["places"] == [] for record in leads.judge(contents))


def test_a_statement_that_stands_alone_is_found_only_there():
    figures = ordinary_towns()
    pick(figures, town="Town C", report_year=2021, year=2021, statement="cash")["amount"] += 9_000_000
    contents = Contents(figures)
    raised = {report[1:]: clues for report in contents.reports if (clues := contradictions.pages_disagree(contents, report))}
    assert list(raised) == [("Town C", 2021)]
    assert abs(raised["Town C", 2021][0]["gap"] - 9_000_000) < 1


def test_an_open_restatement_is_no_contradiction():
    figures = ordinary_towns()
    changed = pick(figures, town="Town C", report_year=2021, year=2021, statement="cash")
    changed |= dict(amount=changed["amount"] + 9_000_000, restated=1)
    contents = Contents(figures)
    assert contradictions.pages_disagree(contents, ("Province", "Town C", 2021)) == []


def test_a_habit_is_measured_without_the_town_itself():
    towns = {("Province", town): [4, 4] for town in TOWNS}
    towns["Province", "Town A"] = [0, 40]
    assert not strong(towns)
    assert strong(towns, ("Province", "Town A"))


def test_an_unusual_jump_is_far_from_expected():
    figures = ordinary_towns()
    for statement in ("performance", "cash"):
        pick(figures, town="Town D", report_year=2022, year=2022, statement=statement)["amount"] *= 2
    contents = Contents(figures)
    expected = expectedAmounts.Expected(contents.reports)
    raised = [report[1:] for report in contents.reports if expectedAmounts.far_from_expected(contents, expected, report)]
    assert raised == [("Town D", 2022)]


def test_a_wrong_figure_for_last_year_is_not_counted_twice():
    figures = ordinary_towns()
    pick(figures, town="Town D", report_year=2022, year=2021, statement="performance")["amount"] *= 3
    contents = Contents(figures)
    report = "Province", "Town D", 2022
    assert contradictions.last_year_changed(contents, report)
    assert expectedAmounts.far_from_expected(contents, expectedAmounts.Expected(contents.reports), report) == []


def test_last_year_changed_compares_two_reports():
    figures = ordinary_towns()
    pick(figures, town="Town E", report_year=2020, year=2019, statement="performance")["amount"] += 5_000_000
    contents = Contents(figures)
    assert [item["name"] for item in contradictions.last_year_changed(contents, ("Province", "Town E", 2020))] == [SHARE]
    assert contradictions.last_year_changed(contents, ("Province", "Town E", 2021)) == []


def test_a_copied_page_belongs_to_the_town_that_can_confirm_it():
    amounts = [2_000_001.25 + 1_111_111 * step for step in range(6)]
    figures = [figure(town, 2020, "budget", f"line {step}", amount) for town in TOWNS[:2] for step, amount in enumerate(amounts)]
    assert {item["town"] for item in contradictions.copied_pages(figures)} == {"Town A", "Town B"}
    figures += [figure("Town A", 2020, "cash", f"line {step}", amount) for step, amount in enumerate(amounts)]
    assert [(item["town"], item["other_town"], item["count"]) for item in contradictions.copied_pages(figures)] == [("Town B", "Town A", 6)]


def test_spending_over_the_budget_needs_its_own_difference_column():
    def row(difference):
        amounts = dict(final=1_000_000, actual=1_500_000, difference=difference)
        return [figure("Town A", 2020, "budget", "personnel services", amount, measure=name, element="expenses") for name, amount in amounts.items()]

    assert [item["gap"] for item in contradictions.over_budget(row(-500_000))] == [500_000]
    assert contradictions.over_budget(row(123)) == []


def towns_with_property(extra=0.0):
    """Ten towns whose property follows purchases and write-offs; Town D's last closing gets the extra amount."""
    figures = []
    for position, town in enumerate(TOWNS):
        held = 100_000_000.0 + 3_000_000 * position
        for year in YEARS:
            bought, lost = 20_000_000.0 + 10_000 * position, 5_000_000.0
            opening, held = held, held + bought - lost + 1_000 * (position + year % 5)
            closing = held + (extra if (town, year) == ("Town D", YEARS[-1]) else 0.0)
            figures += [
                figure(town, year, "position", propertyFlow.PROPERTY, closing),
                figure(town, year, "position", propertyFlow.PROPERTY, opening, year=year - 1),
                figure(town, year, "cash", "purchase construction of property plant and equipment", -bought),
                figure(town, year, "performance", "non cash expenses", lost),
            ]
    return figures


def property_clues(figures):
    contents = Contents(figures)
    usual = propertyFlow.shares(contents.reports)
    return {report[1:]: found for report in contents.reports if (found := propertyFlow.property_not_explained(contents, usual, report))}


def test_property_needs_purchases_to_grow():
    assert property_clues(towns_with_property()) == {}
    raised = property_clues(towns_with_property(extra=40_000_000))
    assert list(raised) == [("Town D", YEARS[-1])]
    (item,) = raised["Town D", YEARS[-1]]
    assert abs(item["gap"] - 40_000_000) < 10_000 and [printed["amount"] < 0 for printed in item["printed"]] == [False, True, False, False]


def test_property_without_purchases_or_with_two_versions_says_nothing():
    figures = [item for item in towns_with_property(extra=40_000_000) if (item["town"], item["statement"]) != ("Town D", "cash")]
    assert property_clues(figures) == {}
    figures = towns_with_property(extra=40_000_000)
    bought = pick(figures, town="Town D", report_year=YEARS[-1], statement="cash")
    assert property_clues([*figures, dict(bought, amount=-1_000_000.0, sheet_id="second page")]) == {}


def test_property_bought_on_several_lines_is_added_up():
    figures = towns_with_property(extra=40_000_000)
    bought = pick(figures, town="Town D", report_year=YEARS[-1], statement="cash")
    rest = [item for item in figures if item is not bought]
    name = "purchase of property plant and equipment "
    parts = [dict(bought, amount=bought["amount"] * share, line=name + part, name=name + part, cell=cell) for share, part, cell in ((0.3, "roads", "B6"), (0.7, "buildings", "B7"))]
    (item,) = property_clues([*rest, *parts])["Town D", YEARS[-1]]
    assert abs(item["gap"] - 40_000_000) < 10_000 and len(item["printed"]) == 5
    assert propertyFlow.added_up([*parts, bought]) == propertyFlow.added_up(parts) == abs(bought["amount"])
    assert property_clues([*rest, *parts, dict(parts[0], amount=-1.0, sheet_id="second page")]) == {}


def test_clues_on_the_same_figure_never_confirm_each_other():
    items = [dict(kind="far from expected", gap=60), dict(kind=propertyFlow.KIND, gap=60)]
    assert leads.by_kind(items, 100) == [0.6]
    assert leads.level(items, 100) == "Unusual"


def test_levels_follow_the_written_rules():
    def one(kind, gap, **details):
        return dict(kind=kind, gap=gap) | details

    assert leads.level([one("far from expected", 9)], 100) == "As Expected"
    assert leads.level([one("far from expected", 60)], 100) == "Unusual"
    assert leads.level([one("far from expected", 60), one("money moved", 5)], 100) == "Very Unusual"
    assert leads.level([one("far from expected", 60), one("money moved", 1)], 100) == "Unusual"
    assert leads.level([one("last year changed", 20)], 100) == "Very Unusual"
    assert leads.level([one("last year changed", 9, regrouped=True)], 100) == "As Expected"
