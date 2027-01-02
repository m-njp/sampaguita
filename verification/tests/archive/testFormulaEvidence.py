from decimal import Decimal

import pytest

from sampaguita.core.shared import ARCHIVE, display, number, read, scaled, tabs
from sampaguita.pdfReview.narrativeSearch import amounts
from sampaguita.readers.statementColumns import resolve


@pytest.mark.parametrize(
    "text",
    [
        "In Thousands of Pesos",
        "In Thousand Pesos",
        "Amounts in PHP 000",
        "In ₱'000",
        "in Philippine Peso, thousands",
        "PHP millions",
    ],
)
def test_units(text):
    assert scaled(text)
    assert not scaled("Amounts in Philippine Pesos")


def test_scaled_amounts_in_running_text():
    found = [value for _, value in amounts("₱3.0 million and P38,058,162.68 in 2024")]
    assert found == [3000000, Decimal("38058162.68")]


def test_fund_axis():
    rows = [
        {"hidden": "0", "cells": [{"address": f"D{position}", "type": "s", "value": value}]}
        for position, value in enumerate(["F101", "2025"], 1)
    ]
    assert resolve({"rows": rows, "merges": []}, 2025) == (set(), "fund column only")


def test_large_decimal_preserves_centavos():
    amount = Decimal("12345678901234.17")
    assert display(amount) == amount


def test_repeat_amounts_are_locators_only():
    cohort = {(row["file"], row["line"]) for row in read("reference/formulaEvidenceOriginal.csv")}
    targets = {}
    for row in read(ARCHIVE / "line_evidence.csv"):
        if (row["file"], row["line"]) in cohort:
            targets.setdefault((row["town"], row["year"]), {}).setdefault(Decimal(row["printed_total"]), []).append(row)
    hits = []
    for tab in tabs():
        wanted = targets.get((tab["town"], tab["report_year"]), {})
        for cell in [cell for row in tab["rows"] for cell in row["cells"]] if wanted else []:
            value = number(cell)
            for row in wanted.get(display(value), []) if value is not None else []:
                assert row["classification"] == "arithmetic only" and row["workbook"] == tab["file"]
                hits.append((row["town"], row["year"], row["period"], tab["sheet"], cell["address"], cell.get("formula")))
    assert sorted(hits) == [
        ("Aparri", "2021", "C", "Comparison", "L34", "L33+L19+L13"),
        ("Tuguegarao City", "2019", "B", "Financial Performance", "J22", None),
        ("Tuguegarao City", "2019", "C", "Financial Performance", "J23", None),
    ]
