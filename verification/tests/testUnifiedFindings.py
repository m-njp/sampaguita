import re
from decimal import Decimal

import pytest

from sampaguita.reports.builders.panelReading import read_panel
from sampaguita.reports.builders.reviewFindings import all_findings

RAW_FORMULA = re.compile(r"positive\(|abs\(|\w_\w|/\(")


@pytest.fixture(scope="module")
def findings():
    return all_findings(read_panel())


def one(findings, town, year, title):
    matches = [
        finding
        for finding in findings
        if (finding["town"], finding["year"], finding["title"]) == (town, year, title)
    ]
    assert len(matches) == 1, matches
    return matches[0]


def test_every_finding_cites_a_source(findings):
    assert [
        (finding["town"], finding["year"], finding["title"])
        for finding in findings
        if not finding["sources"]
    ] == []


def test_no_finding_shows_a_raw_formula(findings):
    for finding in findings:
        assert not RAW_FORMULA.search(f"{finding['title']} {finding['proven']}"), finding
        assert finding["title"] != "Unusual Account Ratio"


def test_workbook_checks_link_the_cells_they_read(findings):
    amulung = one(findings, "Amulung", 2014, "Interfund Balances Do Not Offset")
    book = "../../data/towns/financial-statements/2014/Amulung/Amulung-Annexes-2014.xlsx"
    assert amulung["sources"] == [
        ["FS Workbook (Appendix A-1 D26)", book],
        ["FS Workbook (Appendix A-1 D95)", book],
        ["FS Workbook (Appendix A-2 D23)", book],
        ["FS Workbook (Appendix A-3 D21)", book],
        ["FS Workbook (Appendix A-3 D40)", book],
    ]


def test_restatement_amount_is_the_restated_difference(findings):
    baggao = one(findings, "Baggao", 2025, "Prior-Year MOOE Restated")
    assert baggao["amount"] == "16673380.00"
    assert baggao["figures"] == [
        ["2024 MOOE as First Reported", "257506279.63"],
        ["2024 MOOE as Restated in 2025", "240832899.63"],
        ["Restatement Difference", "-16673380.00"],
    ]
    expenses = one(findings, "Baggao", 2022, "Prior-Year Expenses Restated")
    assert expenses["amount"] == "8011858.07"


def test_every_restatement_shows_a_difference_smaller_than_the_balance(findings):
    restated = [finding for finding in findings if finding["title"].endswith("Restated")]
    assert len(restated) == 11
    for finding in restated:
        values = dict(finding["figures"])
        assert Decimal(finding["amount"]) == abs(Decimal(values["Restatement Difference"]))
        assert Decimal(finding["amount"]) < Decimal(finding["figures"][0][1])


def test_matching_anomalies_fold_into_their_check(findings):
    leads = [finding for finding in findings if finding["kind"] == "Cagayan Anomaly"]
    assert len(leads) == 11
    folded = [
        finding
        for finding in findings
        if "The anomaly ranking flags the same accounts" in finding["proven"]
    ]
    assert sorted((finding["town"], finding["year"]) for finding in folded) == [
        ("Baggao", 2014),
        ("Claveria", 2014),
        ("Piat", 2014),
        ("Santa Praxedes", 2014),
        ("Santo Niño", 2025),
        ("Solana", 2018),
        ("Solana", 2019),
        ("Solana", 2022),
    ]
