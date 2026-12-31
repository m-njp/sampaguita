"""Only PDF data may enter the publication follow-up checks."""

from collections import Counter
from pathlib import Path

from sampaguita.core.shared import SUMMARIES as PDF
from sampaguita.core.shared import read, sha
from sampaguita.pdfReview.fiscalYearFollowup import changes, positions, verify


def test_original_cohort_preserved():
    assert (
        sha(PDF / "summary_lines.csv")
        == "bd1a46a737efa1bee3ef33a5036f7d20420e1c703e6adad0d93ed59304da0d82"
    )
    assert (
        sha(PDF / "summary_position.csv")
        == "a32bfa314271a82e1dbaa17a95f820bdebd91a41255856f1fe746bea2afa8ace"
    )
    verify(PDF, Path("reference"))


def test_no_year_skip_or_town_substitution():
    row = read(PDF / "summary_lines.csv")
    old = next(candidate for candidate in row if candidate["status"] == "arithmetic conflict")
    wrongYear = old | {"year": str(int(old["year"]) + 2), "status": "exact"}
    wrongPlace = old | {"town": "Elsewhere", "year": str(int(old["year"]) + 1), "status": "exact"}
    assert next(changes([old, wrongPlace, wrongYear]))["outcome"] == "no following report"


def test_unchanged_amount_is_not_an_amendment():
    traces = read(PDF / "change_traces.csv")
    assert Counter(trace["outcome"] for trace in traces) == {
        "amount repeated": 29,
        "revision reconciles": 2,
        "revision still conflicts": 6,
        "reading held": 1,
        "no following report": 1,
    }
    assert all(trace["remaining"] == trace["residual"] for trace in traces if trace["outcome"] == "amount repeated")
    assert {
        (trace["town"], trace["year"], trace["line"]) for trace in traces if trace["outcome"] == "revision reconciles"
    } == {("Enrile", "2017", "expenses"), ("Solana", "2017", "equity")}
    assert sum(trace["repeat"] == "True" for trace in traces) == 11
    assert not any(trace["later_same_change"] for trace in traces)
    assert next(trace for trace in traces if trace["town"] == "Rizal")["remaining"] == ""


def test_grouping_and_independent_manual_supplement():
    events = read(PDF / "balance_traces.csv")
    assert sum(int(event["flagged_columns"]) for event in events) == 28 and len(events) == 22
    assert Counter(event["outcome"] for event in events) == {
        "later balanced": 10,
        "same figures repeated": 7,
        "no original report": 3,
        "no following report": 1,
        "new comparative mismatch": 1,
    }
    raw = list(positions(read(PDF / "summary_lines.csv"), read(PDF / "summary_position.csv"), {}))
    assert sum(row["outcome"] == "reading held" for row in raw) == 1
    assert (
        next(event for event in events if event["first_reading"] == "visual supplement")["first_residual"]
        == "-45000.00"
    )
    assert next(event for event in events if event["town"] == "Baggao")["assets_revision"] == "-647543.44"


def test_changed_figures_with_same_residual_are_not_copies():
    rows = read(PDF / "summary_lines.csv")
    cols = [
        row
        for row in read(PDF / "summary_position.csv")
        if row["town"] == "Gattaran" and row["status"] == "difference" and row["residual"] == "-1638249.89"
    ]
    assert len(cols) == 2
    cols[1].update(assets="195942628.52", liabilities="39957977.42")
    assert next(positions(rows, cols, {}))["outcome"] == "revised and unbalanced"


def test_text_controls():
    controls = read(PDF / "pdf_stress.csv")
    assert len(controls) == 4 * 1651
    assert all(control["passed"] == "True" for control in controls)
