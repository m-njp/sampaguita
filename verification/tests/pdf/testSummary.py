from decimal import Decimal

import pytest

from sampaguita.core.shared import ARCHIVE, read
from sampaguita.pdfReview.publishedColumnChecks import calculate
from sampaguita.pdfReview.scopeChecks import scope
from verification.packages.verifyPublishedSummaries import verify_pdf


def printed(year, left, right, change, order="left"):
    return {
        "town": "Test",
        "year": str(year),
        "file": str(year),
        "line": "assets",
        "page": "1",
        "left": left,
        "right": right,
        "change": change,
        "printed": order,
        "selection": "unique reading",
        "unit": "PHP assumed",
        "extraction": "pair",
    }


def test_check_printed_order_and_previous_calculation():
    earlier = printed(2019, "60", "100", "40", "right")
    later = printed(2020, "175", "100", "40")
    rows, balances = calculate([later, earlier], [])
    assert rows[0]["repeat"] and rows[0]["residual"] == Decimal(35)
    assert rows[0]["revision"] == 0
    assert all(balance["status"] == "held" for balance in balances)


@pytest.mark.parametrize(
    "current, prior, change, status",
    [
        ("0", "7", "7", "reverse sign fits"),
        ("1", "0", "0.99", "centavo"),
        ("2", "2", "0", "exact"),
        ("1", "1", "", "change unavailable"),
    ],
)
def test_change_states(current, prior, change, status):
    assert calculate([printed(2020, current, prior, change)], [])[0][0]["status"] == status


def test_tie_cannot_confirm_its_own_calculation():
    printedRow = printed(2020, "90", "60", "30") | {"selection": "exact arithmetic breaks tie"}
    rows, _ = calculate([printedRow], [printedRow | {"reader": "text"}, printedRow | {"reader": "geometry", "change": ""}])
    assert rows[0]["current"] == 90 and rows[0]["status"] == "change tie held"
    assert not rows[0]["computed"]
    rows, _ = calculate([printedRow], [printedRow | {"reader": "text"}, printedRow | {"reader": "geometry", "left": "60"}])
    assert rows[0]["current"] == ""


def test_scope_does_not_use_identity_score_or_workbook():
    assert scope("Due to NGAs in the General Fund was misstated.") == "no internal anchor"
    assert scope("A trust fund was set up. The transfer was late.") == "no internal anchor"
    assert scope("Booked under the Trust Fund instead of General Fund.") == "different fund books"


def test_frozen_report_cases():
    verify_pdf(ARCHIVE)
    rows = read(ARCHIVE / "summary_lines.csv")
    assert len(rows) == 1740
    aparri = next(
        row for row in rows if row["town"] == "Aparri" and row["year"] == "2019" and row["line"] == "liabilities"
    )
    assert aparri["computed"] == "4110950.21" and aparri["repeat"] == "True"
    assert {
        row["line"]: row["revision"]
        for row in rows
        if row["town"] == "Aparri"
        and row["year"] == "2020"
        and row["line"] in ("assets", "liabilities", "equity")
    } == {"assets": "38058162.68", "liabilities": "38058162.68", "equity": "0.00"}
    assert len([row for row in rows if row["repeat"] == "True"]) == 11
    assert any(
        row["town"] == "Abulug" and row["year"] == "2020" and row["page"] == "2"
        for row in read(ARCHIVE / "fund_contrasts.csv")
    )
    assert any(
        row["town"] == "Claveria" and row["year"] == "2014" for row in read(ARCHIVE / "fund_contrasts.csv")
    )
