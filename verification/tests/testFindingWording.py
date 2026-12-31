"""Discrepancy Review wording: every ranked ratio reads as a plain title and sentence, never as a raw formula."""

import re

from sampaguita.discovery.ratioSchema import SCHEMA
from sampaguita.reports.builders.findingWording import describe_anomaly, restatement_pair

RAW_FORMULA = re.compile(r"positive\(|abs\(|\w_\w|/\(")


def anomaly(formula, actual, accounts, town="Baggao", year=2025):
    return dict(
        id=f"anomaly|x-{year}",
        kind="anomaly",
        town=town,
        year=year,
        accounts=accounts,
        text=f"Unusual ratio: {formula} is {actual:.4f}, expected 0.0000; operands {', '.join(accounts)}.",
    )


def test_drrmf_gap_reads_as_a_shortfall():
    title, sentence = describe_anomaly(
        anomaly(
            "positive(sender-closing)/(abs(sender)+abs(closing))",
            0.9636,
            ["closing", "sender"],
            "Solana",
            2022,
        )
    )
    assert title == "DRRMF Balance Below DRRMF Transfer"
    assert sentence == (
        "The Trust Fund DRRMF Closing Balance is below the General Fund Transfer to DRRMF "
        "(gap ratio 0.96; 0 means they match)."
    )


def test_interfund_offset_names_the_fund():
    consolidated = describe_anomaly(
        anomaly("(due_from-due_to)/(abs(due_from)+abs(due_to))", 0.8772, ["due_from", "due_to"])
    )
    assert consolidated == (
        "Due From and Due To Do Not Offset",
        "Due from Other Funds and Due to Other Funds do not offset (imbalance ratio +0.88; 0 means they offset).",
    )
    generalFund = describe_anomaly(
        anomaly(
            "(GF_due_from-GF_due_to)/(abs(GF_due_from)+abs(GF_due_to))",
            -0.25,
            ["GF_due_from", "GF_due_to"],
        )
    )
    assert generalFund[0] == "General Fund Due From and Due To Do Not Offset"


def test_restatement_names_both_reports():
    title, sentence = describe_anomaly(
        anomaly(
            "(prior_mooe-original_mooe)/abs(original_mooe)", -0.0647, ["original_mooe", "prior_mooe"]
        )
    )
    assert title == "Prior-Year MOOE Restated"
    assert (
        sentence
        == "The 2025 report restates 2024 MOOE by -6.5% from the amount first reported in the 2024 report."
    )


def test_same_operands_different_formulas_read_differently():
    share = describe_anomaly(anomaly("sender/(abs(sender)+abs(closing))", 0.5, ["closing", "sender"]))
    gap = describe_anomaly(
        anomaly("positive(sender-closing)/(abs(sender)+abs(closing))", 0.5, ["closing", "sender"])
    )
    assert share[0] != gap[0]
    growth = describe_anomaly(
        anomaly("(expenses-prior_expenses)/abs(prior_expenses)", 0.2, ["expenses", "prior_expenses"])
    )
    restated = describe_anomaly(
        anomaly(
            "(prior_expenses-original_expenses)/abs(original_expenses)",
            0.2,
            ["original_expenses", "prior_expenses"],
        )
    )
    assert growth == (
        "Unusual Year-over-Year Change in Expenses",
        "Total Expenses changed by +20.0% from 2024 to 2025.",
    )
    assert restated[0] == "Prior-Year Expenses Restated"


def test_every_schema_ratio_has_plain_wording():
    assert len(SCHEMA) == 40
    titles = set()
    for ratio in SCHEMA:
        title, sentence = describe_anomaly(anomaly(ratio["formula"], 0.1234, ratio["operands"]))
        assert title != "Unusual Account Ratio", ratio["formula"]
        assert not RAW_FORMULA.search(title + " " + sentence), (ratio["formula"], title, sentence)
        titles.add((title, sentence))
    assert len(titles) == 40


def test_study_pages_show_no_raw_formulas():
    from sampaguita.reports.builders import studyPages

    explanationsPage = studyPages.explanations()
    assert "Anomaly ranking lead" not in explanationsPage
    assert "Solana 2022</b> DRRMF Balance Below DRRMF Transfer" in explanationsPage
    assert "Baggao 2025</b> Prior-Year MOOE Restated" in explanationsPage
    for page in (explanationsPage, studyPages.anomalies()):
        assert not RAW_FORMULA.search(re.sub(r"<[^>]+>", " ", page)), RAW_FORMULA.search(page)
        assert "Unusual Account Ratio" not in page


def test_restatement_pair_is_found_from_operand_names():
    assert restatement_pair(["original_mooe", "prior_mooe"]) == ("original_mooe", "prior_mooe")
    assert restatement_pair(["original_expenses", "original_transfer_out", "prior_transfer_out"]) == (
        "original_transfer_out",
        "prior_transfer_out",
    )
    assert restatement_pair(["expenses", "prior_expenses"]) is None
