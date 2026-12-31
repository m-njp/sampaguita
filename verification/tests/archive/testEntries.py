from collections import Counter
from decimal import Decimal

import pytest

from sampaguita.core.shared import ARCHIVE, read
from verification.checks.entryChecks import calculations, key, literal, review, selected
from verification.packages.verifyEntryLedger import load


def test_frozen_scope_and_support():
    original = read("reference/entryReplayOriginal.csv")
    rows = read(ARCHIVE / "revisions.csv")
    assert [row for row in rows if selected(row)] == original
    records = read(ARCHIVE / "entry_review.csv")
    assert len(records) == 51 and set(map(key, records)) == set(map(key, original))
    assert Counter(record["level"] for record in records if record["finding"] == "unexplained discrepancy") == {
        "formula trace": 3,
        "arithmetic match": 5,
        "partial evidence": 18,
        "unresolved": 5,
    }
    assert Counter(record["level"] for record in records if record["finding"] == "same printed amount") == {
        "formula trace": 2,
        "arithmetic match": 15,
        "partial evidence": 3,
    }
    assert {record["cause"] for record in records} == {"not established"}
    cells = read(ARCHIVE / "entry_cells.csv")
    assert len({(cell["workbook"], cell["sheet"], cell["cell"]) for cell in cells}) == 330
    assert all(cell["amount"] == cell["reread"] and cell["formula"] == cell["formula_reread"] for cell in cells)
    assert sum(len(record["calculations"].split()) for record in records) == 83


@pytest.mark.parametrize(
    "state,scope",
    [
        ("blank cell", "consolidated"),
        ("dash", "consolidated"),
        ("amount", "trust fund"),
        ("unresolved column", "consolidated"),
    ],
)
def test_invalid_terms(state, scope):
    with pytest.raises(ValueError, match="Unavailable"):
        calculations(
            {"revision": "0", "calculations": "revision=A.F8"},
            {"A.F8": {"scope": scope, "amount": "0", "state": state}},
        )


def test_no_formula_or_sign_guessing():
    assert literal("15.25-10.10", 2) == (Decimal("-10.10"), Decimal("5.15"))
    with pytest.raises(ValueError):
        literal("SUM(D9:D13)", 2)
    with pytest.raises(ValueError, match="Stale"):
        calculations(
            {"revision": "10", "calculations": "revision=A.D9#2"},
            {"A.D9": {"state": "amount", "scope": "consolidated", "amount": "14", "formula": "5+10"}},
        )


def test_formula_chains():
    rows = read(ARCHIVE / "entry_cells.csv")

    def formulas(town, year, line):
        return {row["ref"]: row["formula"] for row in rows if key(row) == (town, year, line)}

    equity = formulas("Lal-Lo", "2019", "equity")
    assert [
        equity[reference] for reference in ("A.D41", "AE.C18", "AE.C13", "AE.C12", "AE.C17", "AE.C16", "AP.D29", "AP.D28")
    ] == [
        "'Changes in Equity'!C18",
        "C13+C17",
        "C12+C11+C9",
        "-4302055.52+12500000",
        "C16+C15",
        "Performance!D29",
        "D25+D27+D28",
        "-78616601.41+24300000",
    ]
    assets = formulas("Lal-Lo", "2019", "assets")
    assert [assets[reference] for reference in ("A.D22", "A.D14", "A.D11")] == [
        "D20+D14",
        "SUM(D10:D13)",
        "118440523.63+36800000",
    ]
    aparriAssets = formulas("Aparri", "2020", "assets")
    assert [aparriAssets[reference] for reference in ("A.D19", "A.D12", "A.D9")] == [
        "D17+D12",
        "SUM(D8:D11)",
        "15966656.98+38058162.68",
    ]
    assert formulas("Aparri", "2018", "expenses")["B.F21"] == "52322884.38-6358696.47"
    camalaniugan = formulas("Camalaniugan", "2019", "equity")
    assert [camalaniugan[reference] for reference in ("B.G38", "BE.E20", "BE.E15", "BE.E14")] == [
        "'Net Assets'!E20",
        "E19+E15",
        "SUM(E11:E14)",
        "-6792322.99-422000",
    ]


def test_candidate_residuals_retained():
    rows = read(ARCHIVE / "entry_review.csv")
    values = {key(row): [Decimal(residual) for residual in row["test_residuals"].split(" | ") if residual and Decimal(residual)] for row in rows}
    assert values["Lal-Lo", "2020", "revenue"] == [Decimal("-.10")]
    assert values["Aparri", "2017", "expenses"] == [Decimal(-42000)]
    assert sum(bool(residuals) for residuals in values.values()) == 6


def test_review_promotion_rejected():
    def altered(root, name):
        rows = load(root, name)
        if name == "entry_review":
            rows[0]["level"] = "formula trace"
        return rows

    with pytest.raises(ValueError, match="Changed review notes"):
        review(altered, ARCHIVE, read(ARCHIVE / "revisions.csv"), {})
