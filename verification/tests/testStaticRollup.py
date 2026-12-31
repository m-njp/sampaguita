"""Unit and raw workbook controls for the structural checks."""

from collections import Counter
from decimal import Decimal
from zipfile import ZipFile

import pytest

from sampaguita.accounting.staticRollup import TOLERANCE, audit_sheet, has_formulas
from sampaguita.core.shared import DATA, read, sha, tabs
from sampaguita.readers.worksheetDecoder import sheets


def worksheet(*rows):
    return {
        "town": "Example",
        "report_year": "2020",
        "sheet": "Statement",
        "file": "example.xlsx",
        "sha256": "a" * 64,
        "rows": [
            {
                "row": str(position),
                "cells": [
                    {"address": f"{column}{position}", "type": "n", "value": str(value)}
                    for column, value in zip("ABCDE", row, strict=False)
                    if value is not None
                ],
            }
            for position, row in enumerate(rows, 1)
        ],
    }


def test_nested_subtotals_are_consumed_once():
    sheet = worksheet((1, 4), (2, 5), (3, 9), (5, 3), (2, 8), (7, 11), (10, 20))
    nodes = {row["cell"]: row for row in audit_sheet(sheet)}
    assert set(nodes) == {"A3", "B3", "A6", "B6", "A7", "B7"}
    assert nodes["A7"]["children"] == ["A3", "A6"]
    assert nodes["B7"]["children"] == ["B3", "B6"]
    assert nodes["A7"]["start_row"] == 1 and nodes["A7"]["end_row"] == 6
    assert nodes["A7"]["siblings"] == ["B7"]
    assert all(row["residual"] == Decimal(0) for row in nodes.values())


def test_decimal_boundary_and_signed_terms():
    rows = audit_sheet(worksheet(("0.1", "5.1"), ("0.2", "-2.3"), ("0.3", "2.75")))
    assert [row["residual"] for row in rows] == [Decimal(0), -TOLERANCE]
    assert not audit_sheet(worksheet(("0.1", "5.1"), ("0.2", "-2.3"), ("0.3", "2.74999")))


@pytest.mark.parametrize(
    "rows",
    [
        [(1,), (2,), (3,)],
        [(1, 2), (0, 3), (1, 5)],
        [(1, 2), (None, 0), (2, 3), (3, 5)],
        [(1, 2), (), (2, 3), (3, 5)],
        [(1, 5), (4, 7), (2, 5), (7, 12)],
        [(1, 5), (4, 7), (2, 3), (7, 8)],
        [(1, 2), (4, 3), (5, 0)],
    ],
)
def test_reject_coincidences(rows):
    assert not audit_sheet(worksheet(*rows))


def test_only_unambiguous_edge_omission_is_cited():
    [finding] = audit_sheet(worksheet((2, -7), (5, 3), (6, 8), (13, 11)))
    assert finding["status"] == "ARITHMETIC_DISCREPANCY"
    assert finding["siblings"] == ["A4"]
    assert finding["omitted_cell"] == "B1"
    assert finding["residual"] == -finding["omitted_value"] == Decimal(7)
    assert finding["children"] == ["B1", "B2", "B3"]


def test_shared_sum_and_anchored_ranges():
    sheet = worksheet((1, 5, 8), (4, 7, 2), (3, 4, 3), (8, 16, 10))
    firstCell, secondCell, thirdCell = sheet["rows"][-1]["cells"]
    firstCell.update(formula="SUM(A$1:A3)", attributes={"t": "shared", "si": "4", "ref": "A4:B4"})
    secondCell.update(formula=None, attributes={"t": "shared", "si": "4"})
    thirdCell.update(formula="=sum($C$1:$C$2)")
    [finding] = audit_sheet(sheet)
    assert [formula["formula_cell"] for formula in finding["formulas"]] == ["A4", "A4", "C4"]
    assert finding["nonzero_impact"]
    [boundary] = finding["boundaries"]
    assert boundary["cell"] == "C3" and boundary["range_delta"] == Decimal(3)
    thirdCell.update(formula="SUM('Other'!C1:C2)")
    assert not audit_sheet(sheet)


def test_uncached_and_circular_ranges_do_not_prove_an_amount():
    sheet = worksheet((1, 5), (4, 7), (3, 4), (8, 12))
    firstCell, secondCell = sheet["rows"][-1]["cells"]
    firstCell.update(formula="SUM(A1:A4)")
    secondCell.update(formula="SUM(B1:B2)")
    [finding] = audit_sheet(sheet)
    assert finding["formulas"][0]["self_reference"] and not finding["nonzero_impact"]
    firstCell.update(formula="SUM(A1:A3)", value=None)
    [finding] = audit_sheet(sheet)
    assert finding["formulas"][0]["value"] is None and not finding["nonzero_impact"]


def raw_sheet(town, year, name):
    [book] = [
        row
        for row in read(DATA / "financial-statements/index.csv")
        if row["municipality"] == town and row["report_year"] == str(year) and row["kind"] == "annex_workbook"
    ]
    source = DATA / book["file"]
    assert sha(source) == book["sha256"]
    with ZipFile(source) as archive:
        sheet = next(sheet for sheet in sheets(archive) if sheet["sheet"] == name)
    return book | {"town": town} | sheet


def test_abulug_asymmetry_has_a_blank_boundary():
    sheet = raw_sheet("Abulug", 2014, "Annex 1.1")
    assert all(cell["address"] != "E16" for row in sheet["rows"] for cell in row["cells"])
    [finding] = [row for row in audit_sheet(sheet) if row["cell"] == "C17"]
    assert finding["status"] == "FORMULA_RANGE_ASYMMETRY"
    assert [(formula["cell"], formula["formula"]) for formula in finding["formulas"]] == [
        ("C17", "SUM(C13:C16)"),
        ("E17", "SUM(E13:E15)"),
    ]
    assert not finding["nonzero_impact"] and finding["boundaries"] == []


@pytest.mark.parametrize(
    "town, year, name, parent, shorter, longer, edge, amount",
    [
        ("Allacapan", 2014, "Annex 1.2", "I24", "I22:I23", "G20:G23", "I20", "73125088"),
        ("Ballesteros", 2014, "Annex 1.2", "I27", "I24:I26", "G22:G26", "I22", "58157903"),
        ("Enrile", 2014, "Annex D-1", "G50", "G47:G48", "D47:D49", "G49", "45000"),
        ("Lal-Lo", 2014, "Annex 2", "L15", "L11:L13", "F11:F14", "L14", "139738.54000000004"),
        ("Lasam", 2014, "Annex 1.2", "I28", "I23:I27", "G21:G27", "I21", "71315526"),
        ("Tuguegarao City", 2014, "Annex D.2", "I44", "I42:I43", "E41:E43", "I41", "525809.54"),
        ("Rizal", 2015, "Annex E_SAAOB", "D41", "D37:D39", "B37:B40", "D40", "11992578.289999999"),
        ("Solana", 2016, "E2", "D20", "D13:D16", "C13:C19", "D18", "100000"),
        ("Lasam", 2017, "Annex B", "D80", "D78:D79", "G77:G79", "D77", "25000"),
        ("Sanchez Mira", 2018, "C", "L24", "L21:L23", "E20:E23", "L20", "38720582.710000001"),
    ],
)
def test_raw_nonzero_range_differences(town, year, name, parent, shorter, longer, edge, amount):
    sheet = raw_sheet(town, year, name)
    cells = {cell["address"]: cell for row in sheet["rows"] for cell in row["cells"]}
    [(finding, boundary)] = [
        (row, boundary)
        for row in audit_sheet(sheet)
        for boundary in row["boundaries"]
        if boundary["parent"] == parent and boundary["cell"] == edge
    ]
    assert finding["nonzero_impact"] and finding["sheet_state"] == "visible"
    assert finding["sha256"] == sheet["sha256"]
    assert cells[parent]["formula"] == f"SUM({shorter})"
    assert cells[boundary["reference"]]["formula"] == f"SUM({longer})"
    assert Decimal(cells[edge]["value"]) == boundary["value"] == Decimal(amount)


def test_raw_static_piat():
    sheet = raw_sheet("Piat", 2020, "Appendix E")
    assert not has_formulas(sheet)
    [finding] = [row for row in audit_sheet(sheet) if row["cell"] == "E39"]
    assert finding["status"] == "ARITHMETIC_DISCREPANCY"
    assert finding["siblings"] == ["C39", "D39"]
    assert finding["children"] == ["E36", "E37", "E38"]
    assert finding["omitted_cell"] == "E36"
    assert finding["computed"] == Decimal("5428836.18")
    assert finding["value"] == Decimal("3947225")
    assert finding["residual"] == Decimal("-1481611.18")


def test_full_structural_gates():
    counts = Counter()
    for sheet in tabs():
        counts["formula" if has_formulas(sheet) else "static"] += 1
        findings = audit_sheet(sheet)
        nodes = {finding["cell"]: finding for finding in findings if finding["status"] == "VERIFIED_ROLLUP"}
        counts["nonzero_ranges"] += sum(finding.get("nonzero_impact", False) for finding in findings)
        for node in nodes.values():
            assert abs(node["residual"]) <= TOLERANCE and node["siblings"]
            assert all(nodes[peer]["start_row"] == node["start_row"] for peer in node["siblings"])
            coverage = sum(
                nodes[child]["end_row"] - nodes[child]["start_row"] + 2 if child in nodes else 1
                for child in node["children"]
            )
            assert coverage == node["end_row"] - node["start_row"] + 1
            counts["exact"] += node["residual"] == 0
    assert (counts["formula"], counts["static"]) == (2304, 3168)
    assert counts["exact"] >= 500
    assert counts["nonzero_ranges"] >= 10
