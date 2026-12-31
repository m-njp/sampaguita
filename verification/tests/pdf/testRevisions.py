"""Cross-period controls and archive regression tests for the PDF-only lab."""

from collections import Counter
from decimal import Decimal
from zipfile import ZipFile

import pytest

from sampaguita.core.shared import SUMMARIES, TRACES, read
from sampaguita.pdfReview.narrativeSearch import amounts, net_checks, search
from sampaguita.pdfReview.revisionTraces import compare, index, interpret, relationships, trace
from verification.packages.verifyRevisionTraces import verify


def test_exact_scope_and_label_boundary():
    cases = read(TRACES / "revisions.csv")
    assert len(cases) == len({row["id"] for row in cases}) == 117
    assert len({(caseRecord["town"], caseRecord["year"]) for caseRecord in cases}) == 66
    assert Counter(row["cause"] for row in cases) == {"inferred": 5, "unresolved": 112}
    for row in cases:
        assert int(row["year"]) == int(row["fiscal_year"]) + 1
        assert Decimal(row["reprint"]) - Decimal(row["original"]) == Decimal(row["delta"]) != 0
        assert "disputed" not in row["checks"]
        if row["town"] == "Rizal" and row["year"] == "2025":
            assert row["cause"] == "unresolved"
    assert not [caseRecord for caseRecord in cases if caseRecord["town"] == "Gattaran" and caseRecord["year"] in ("2024", "2025")]


def test_both_columns_and_abstentions():
    for side in ("left", "right"):
        inputs = {
            ("A", 2000): {
                line: {"printed": side, "page": "1", "current": current, "prior": prior, "file": "file"}
                for line, current, prior in (("revenue", "20", "0"), ("expenses", "2", "2"))
            }
        }
        line = "Net Income " + ("18.00 (P 2.00)" if side == "left" else "₱ (2.00) 18.00")

        def net(text, inputs=inputs):
            return list(net_checks({("A", 2000): {1: text}}, inputs))

        assert [row["residual"] for row in net(line)] == [0, 0]
        assert not net(line + " " + line)
        assert not net(line.replace("2.00)", "2.00"))
        assert not net("Net Income 180.00 123.00%")
        inputs["A", 2000]["revenue"]["prior"] = ""
        assert len(net(line)) == 1


def test_scaled_amounts_and_period_boundaries():
    assert [value for _, value in amounts("₱3.0 million and P38,058,162.68")] == [
        3000000,
        Decimal("38058162.68"),
    ]
    reports = {(town, year): {1: "₱1,000.00"} for town, year in [("A", 2000), ("A", 2001), ("B", 2001)]}
    tables = {key: {"assets": {"file": "test"}} for key in reports}
    changes = [{"town": "A", "year": 2002, "delta": -1000, "id": "A 2002 assets"}]
    hits = list(search(reports, tables, changes, []))
    assert [(hit["town"], hit["year"]) for hit in hits] == [("A", 2001)]
    assert not list(search(reports, tables, [changes[0] | {"delta": 100}], []))


def test_all_revisions_use_confirmed_predecessors():
    tables = index(read(SUMMARIES / "summary_lines.csv"))
    broken = read(TRACES / "revisions.csv")[0] | {"revision": "1"}
    del tables[broken["town"], int(broken["year"]) - 1]
    with pytest.raises((KeyError, ValueError)):
        list(trace(tables, [broken], []))


def test_exact_relationships_are_separate_from_cause():
    old = {"assets": 10, "liabilities": 7, "equity": 3}
    new = {"assets": 12, "liabilities": 8, "equity": 4}
    delta = {"assets": 2, "liabilities": 1, "equity": 1, "revenue": 2, "expenses": 1}
    links = relationships(old, new, delta)
    assert len(links) == 3 and links["equity"] == ["equity change equals change in implied net"]
    assert not relationships(old, new, {"equity": 1, "revenue": 1})
    with pytest.raises(ValueError):
        interpret(
            [{"id": "X", "town": "A", "checks": "", "fiscal_year": 2000, "delta": 2}],
            [
                {
                    "affected_ids": "X",
                    "town": "B",
                    "publication": "2000",
                    "decision": "amount match",
                    "anchor": "2",
                }
            ],
        )


def test_reader_disagreements_are_never_replaced_by_visual_supplements():
    rows = [
        {
            "id": "a",
            "town": "t",
            "year": 2020,
            "fiscal_year": 2019,
            "line": "equity",
            "original": 0,
            "reprint": 2,
            "original_page": "1",
            "later_page": "1",
        }
    ]
    independent = [{"town": "t", "year": "2019", "line": "equity", "current": "99", "page": "1"}]
    visual = [independent[0] | {"field": "current", "amount": "0"}]
    assert [result["outcome"] for result in compare(rows, independent, visual)] == ["different", "held"]


def test_scored_readings():
    checks = read(TRACES / "amount_checks.csv")
    assert Counter((check["method"], check["outcome"]) for check in checks) == {
        ("second reader", "match"): 228,
        ("visual", "match"): 6,
    }
    nets = read(TRACES / "net_checks.csv")
    assert len(nets) == 162
    assert {(net["town"], net["side"]): net["residual"] for net in nets if Decimal(net["residual"])} == {
        ("Amulung", "prior"): "12845291.33",
        ("Amulung", "current"): "13829263.27",
        ("Rizal", "prior"): "31012591.01",
        ("Rizal", "current"): "377615.12",
    }


def test_shareable_revision_traces(tmp_path):
    with ZipFile(TRACES / "Sampaguita-Phase-F.zip") as package:
        assert package.testzip() is None
        for name in package.namelist():
            assert "/" not in name and "\\" not in name
            (tmp_path / name).write_bytes(package.read(name))
    verify(tmp_path)
    traceFile = tmp_path / "revisions.csv"
    traceFile.write_bytes(traceFile.read_bytes().replace(b"inferred", b"proven", 1))
    with pytest.raises(ValueError, match="Changed file"):
        verify(tmp_path)


def test_context_is_separate_from_cause():
    notes = read(TRACES / "review.csv")
    documented = [note for note in notes if note["decision"] == "documented effect"]
    assert documented and all(not note["affected_ids"] for note in documented)
    assert any("understatement of Trust Liabilities" in note["excerpt"] for note in documented)
    assert Counter(row["kind"] for row in read(TRACES / "passages.csv")) == {
        "amount": 15,
        "wording": 49,
        "caption": 4,
        "net residual": 4,
    }
