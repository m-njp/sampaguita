from decimal import Decimal

import pytest

from sampaguita.accounting.openingBalances import opening
from sampaguita.accounting.yearContinuity import build, compare
from sampaguita.core.shared import ARCHIVE, read
from verification.packages.verifyEntryLedger import verify


def observation(year, amount, **fields):
    return {
        "town": "Example",
        "year": str(year),
        "line": "assets",
        "file": "sample.pdf",
        "page": "1",
        "amount": amount,
        "base": amount,
        "adjustment": "0.00",
        "gap": "0.00",
        "scope": "consolidated",
        "scope_cells": "A1=All Funds",
        "cell": "E17",
        "axis": "E6",
        "formula": "",
        "header": "2025 2024",
        "decision": "as printed",
    } | fields


@pytest.mark.parametrize(
    "header,scope,expected",
    [
        ("2025 2024 (As Restated)", "consolidated", "explicit comparative restatement"),
        ("2024 (Restated) 2025", "consolidated", "explicit comparative restatement"),
        ("2025 2024 (As Restated)", "general fund", "not established"),
        ("2025 2024", "consolidated", "not established"),
        ("Restated Balance", "consolidated", "not established"),
        ("2025 2024 restated in Part II", "consolidated", "not established"),
        ("2025 2023 (Restated)", "consolidated", "not established"),
    ],
)
def test_comparative_label(header, scope, expected):
    result = compare(
        observation(2024, "100"),
        observation(2025, "90", header=header, scope=scope),
        observation(2025, "110"),
    )
    assert result["restatement"] == expected
    assert (result["revision"], result["movement"], result["total_change"]) == (-10, 20, 10)


def test_incomplete_comparisons():
    prior = observation(2024, "0.00")
    base = observation(2025, "30", base="25", adjustment="", gap="5")
    current = observation(2025, "70")
    assert compare(prior, base, current)["finding"] == "unexplained discrepancy"
    assert compare(prior, base, current)["unresolved"] == 5
    assert compare(prior | {"amount": ""}, base, current)["finding"] == "held reading"
    assert compare(prior, base | {"axis": ""}, current)["finding"] == "insufficient workbook evidence"
    assert not build([prior | {"period": "C"}, current | {"period": "C", "year": "2026"}])
    with pytest.raises(ValueError, match="Duplicate"):
        build([current | {"period": "C"}] * 2)


@pytest.mark.parametrize(
    "openingYear, policy, scope, status",
    [
        (2025, "0", "consolidated", "opening restatement"),
        (2025, None, "consolidated", "incomplete components"),
        (2025, "0", "general fund", "insufficient scope"),
        (2024, "0", "consolidated", "opening date conflict"),
        (2025, "1", "consolidated", "conflicting figures"),
    ],
)
def test_opening_components(openingYear, policy, scope, status):
    meta = {
        "town": "Example",
        "year": "2025",
        "file": "demo",
        "sheet": "Equity",
        "scope": scope,
        "sha256": "demo",
        "scope_cells": "A1",
    }
    sheet = {"report_year": "2025", "merges": [], "rows": []}
    for position, (name, value) in enumerate(
        [
            ("Equity", "2025"),
            (f"Balance at January 1 {openingYear}", "100"),
            ("Change in Accounting Policy", policy),
            ("Prior period errors", "-8"),
            ("Restated Balance", "92"),
        ],
        1,
    ):
        cells = [{"address": f"A{position}", "type": "s", "value": name}]
        if value is not None:
            cells.append({"address": f"D{position}", "type": "n", "value": value})
        sheet["rows"].append({"row": str(position), "hidden": "0", "cells": cells})
    assert opening(sheet, meta)["finding"] == status


def test_archive_and_regressions():
    counts = verify(ARCHIVE)
    assert [
        counts[field]
        for field in (
            "Governments",
            "Reports",
            "Consecutive pairs",
            "Account comparisons",
            "same printed amount",
            "held reading",
            "Changed amounts",
        )
    ] == [29, 348, 319, 1595, 1406, 80, 109]
    assert counts["Explicit comparative restatements"] == 0
    assert counts["Separate opening restatements"] == 126
    assert counts["Changed-case amounts located by position"] == 327
    assert sum(row["found"] != "True" for row in read(ARCHIVE / "revision_checks.csv")) == 0
    rows = {(row["town"], row["year"], row["line"]): row for row in read(ARCHIVE / "revisions.csv")}
    checks = [
        ("Lal-Lo", "2019", "assets", "unexplained discrepancy", "36800000.00", "0.00"),
        ("Lal-Lo", "2025", "expenses", "transfer presentation match", "-117019265.90", "0.00"),
        ("Solana", "2025", "liabilities", "workbook revision", "-12968616.81", "-12968616.81"),
        ("Santa Praxedes", "2025", "revenue", "base and presentation changed", "1026707.20", "23925.00"),
        ("Baggao", "2022", "expenses", "same printed amount", "0.00", "8011858.07"),
        ("Gattaran", "2016", "expenses", "insufficient workbook evidence", "139027038.47", ""),
    ]
    for town, year, line, finding, difference, workbookValue in checks:
        row = rows[town, year, line]
        assert (row["finding"], row["revision"], row["base_change"]) == (finding, difference, workbookValue)
    assert rows["Gattaran", "2016", "expenses"]["a"] == "0.00"
    assert rows["Amulung", "2017", "expenses"]["repeated_older_value"] == "True"
    assert rows["Lal-Lo", "2019", "assets"]["link"] == "balanced position changes"
    assert (
        sum(
            1
            for row in rows.values()
            if row["finding"] == "same printed amount" and Decimal(row["base_change"] or 0)
        )
        == 20
    )
    for row in rows.values():
        if row["revision"]:
            assert Decimal(row["total_change"]) == Decimal(row["revision"]) + Decimal(row["movement"])
