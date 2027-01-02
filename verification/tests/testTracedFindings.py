from datetime import datetime
from decimal import Decimal

import pytest

from sampaguita.reports.builders import newWorkbookPage, tracedFindings
from sampaguita.structure.cellReread import reread

RIZAL = dict(province="Cagayan", town="Rizal", year=2015, level="As Expected", places=[])
GAP = dict(
    town="Rizal", reportYear=2015, year=2015, line="liabilities", side="current", summary=3_000_000, workbook=5_000_000, workbookPlace="Position G32",
    summaryPlace="Page 1", file="summary.pdf", nextSummary=5_000_000, gap=-2_000_000, left=0, answer="One missing term", note="",
    terms=[dict(caption="Deferred Credits", place="Position G31", amount=2_000_000, sign=-1)],
)  # fmt: skip


def workbook(*figures):
    return dict(file="a.xlsx", figures=[dict(sheet=sheet, cell=cell, amount=amount, file="a.xlsx") for sheet, cell, amount in figures])


@pytest.fixture(autouse=True)
def no_saved_gaps(tmp_path, monkeypatch):
    monkeypatch.setattr(tracedFindings, "GAPS", tmp_path / "gaps.json")


def test_every_slip_has_a_difference_of_a_million_or_more():
    for item in tracedFindings.read(tracedFindings.SLIPS):
        assert abs(tracedFindings.slip(item, "a.xlsx")["gap"]) >= tracedFindings.SMALLEST, item["name"]


def test_a_slip_is_shown_only_while_the_workbook_still_prints_it():
    [found] = tracedFindings.findings(RIZAL, [workbook(("Annex E_SAAOB", "D41", 44_787_956.34))])
    assert found["group"] == tracedFindings.ADD_UP and found["gap"] == Decimal("-11992578.29")
    assert tracedFindings.findings(RIZAL, [workbook(("Annex E_SAAOB", "D41", 56_780_534.63))]) == []
    assert tracedFindings.findings(RIZAL | dict(province="Elsewhere"), [workbook(("Annex E_SAAOB", "D41", 44_787_956.34))]) == []


def test_a_summary_gap_names_what_was_left_out():
    found = tracedFindings.summary_gap(GAP, "a.xlsx")
    assert found["words"] == "The summary leaves out Deferred Credits. The next summary prints the workbook's amount instead."
    amounts = {name: amount for _, name, amount, _ in found["rows"]}
    assert amounts["Workbook"] + amounts["Deferred Credits"] == amounts["Summary"]
    assert "Deferred Credits" in newWorkbookPage.traced(found)["body"]


def test_a_date_is_not_an_amount():
    assert reread(datetime(2025, 12, 31)) is None
    assert reread(1250.5) == Decimal("1250.5")
