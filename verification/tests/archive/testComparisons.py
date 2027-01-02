import pytest

from sampaguita.accounting.yearContinuity import compare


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
