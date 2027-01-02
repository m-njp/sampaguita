from types import SimpleNamespace

from sampaguita.accounting import equationTerms, graphBinder
from sampaguita.accounting.graphBinder import Binding
from sampaguita.structure.mathGraph import Edge, MathGraph, Node

ROWS = {21: "Surplus from Operations", 24: "Subsidy From", 25: "Subsidy To", 26: "Net Subsidy", 27: "Surplus for the Period"}
YEARS = (2031, 2030)


def graph():
    nodes = {row: Node(row, f"book:r{row}", caption, 0, {}, {}) for row, caption in ROWS.items()}
    edges = {26: Edge("sum", 26, ((1, 24), (-1, 25)), YEARS), 27: Edge("sum", 27, ((1, 21), (1, 26)), YEARS)}
    return MathGraph("Performance", "book", "performance", YEARS, nodes, edges)


def test_a_net_line_is_not_one_of_the_amounts_inside_it():
    rows = dict(transfer_in=26, transfer_out=25, surplus=27)
    assert set(equationTerms.sums_of_other_terms(graph(), rows)) == {"transfer_in"}


def test_the_total_of_an_equation_may_contain_its_terms():
    assert equationTerms.sums_of_other_terms(graph(), dict(transfer_in=24, transfer_out=25, surplus=27)) == {}


def test_an_equation_turned_around_stays():
    nodes = {row: Node(row, f"book:r{row}", caption, 0, {}, {}) for row, caption in {5: "Total Assets", 8: "Total Liabilities", 9: "Net Assets"}.items()}
    edges = {9: Edge("difference", 9, ((1, 5), (-1, 8)), YEARS)}
    position = MathGraph("Position", "book", "position", YEARS, nodes, edges)
    assert equationTerms.sums_of_other_terms(position, dict(assets=5, liabilities=8, equity=9)) == {}


def test_a_refused_row_gives_no_amount_and_says_why(monkeypatch):
    binding = Binding(graph(), dict(transfer_in=26, transfer_out=25))
    decided = {(account, year): dict(row=f"book:r{row}", cell="D1", value="1.00") for account, row in binding.rows.items() for year in YEARS}
    monkeypatch.setattr(graphBinder, "bind_book", lambda *_: (dict(decided), [binding]))
    found, [kept] = equationTerms.read_book([], [], SimpleNamespace(), None, YEARS)
    assert kept.rows == dict(transfer_out=25)
    for year in YEARS:
        assert found["transfer_out", year]["cell"] == "D1"
        assert not found["transfer_in", year]["cell"] and "contains transfer_out" in found["transfer_in", year]["refused"]
