"""The page Where to Look says what the figures say, in plain words, and accuses nobody."""

import json
import re

from sampaguita.clues.leads import LEVELS
from sampaguita.core.shared import RESULTS
from sampaguita.reports.builders import leadWording, lookPage
from sampaguita.reports.builders.branding import asset
from sampaguita.reports.builders.brokenTotalCards import KIND

ACCUSING = re.compile(r"\b(?:fraud|wrongdoing|illegal|stolen|corrupt|guilty|hid|fake|manipulat\w*|error)\b", re.I)


def printed(amount, statement="performance", year=2022, reportYear=2022, caption="1. Share from National Taxes", **changes):
    return dict(
        amount=amount, statement=statement, year=year, report_year=reportYear, caption=caption, fund="all", measure="amount", file="data/a b.xlsx", sheet="S", cell="B2"
    ) | changes


def test_sentences_give_both_amounts():
    clue = dict(kind="pages disagree", year=2022, printed=[printed(248_198_513, "budget"), printed(248_198_513, "cash"), printed(385_491_698)])
    assert leadWording.sentence(clue) == (
        "Share from National Taxes: ₱248.2 million on Budget Comparison and Cash Flows, but ₱385.5 million on Financial Performance."
    )
    changed = dict(kind="last year changed", printed=[printed(29_301_195, year=2021, reportYear=2021), printed(3_081_214, year=2021)])
    assert leadWording.sentence(changed) == (
        "Share from National Taxes for 2021: ₱29.3 million in the 2021 report, but ₱3.1 million in the 2022 report."
    )


def test_amounts_that_look_alike_are_written_in_full():
    assert leadWording.told_apart(1_641_000_000, 1_642_000_000) == ["₱1,641,000,000.00", "₱1,642,000,000.00"]
    assert leadWording.pesos(-2_146_826_259) == "−₱2.15 billion"


def test_labels_lose_their_numbering():
    assert leadWording.line_name("1.      Share from the National Internal Revenue Taxes (IRA)") == "Share from the National Internal Revenue Taxes (IRA)"
    assert leadWording.line_name("LESS: PERSONNEL SERVICES") == "Personnel Services"


def test_every_saved_lead_can_be_shown():
    records = json.loads((RESULTS / "whereToLook/leads.json").read_text(encoding="utf8"))
    reports = lookPage.look_data(records, {})
    leads = [lead for report in reports for lead in report["leads"]]
    assert leads and {report["level"] for report in reports} <= set(LEVELS)
    assert len({lead["id"] for lead in leads}) == len(leads)
    for lead in leads:
        assert lead["title"] and lead["reasons"] and lead["rows"]
        for text in [clue["text"] for clue in lead["clues"]] + lead["reasons"]:
            assert not ACCUSING.search(text), text


def test_script_knows_every_level():
    script = asset("look.js")
    assert all(f'"{level}"' in script for level in LEVELS)


def test_explained_transfers_and_rankings_are_not_called_proven():
    def finding(kind, status):
        return dict(town="Solana", year=2022, kind=kind, status=status, title=kind)

    shown = [finding("Balance", "Unresolved"), finding("Cagayan Anomaly", "Unresolved"), finding("Region I Transfer", "Explained")]
    assert lookPage.proven_errors([*shown, shown[0]]) == {("Solana", 2022): [dict(title="Balance", text="", rows=[])]}


def broken(town, year, reportYear, amount):
    return dict(
        town=town, year=year, report_year=reportYear, kind=KIND, status="Unresolved", title="Total Assets Does Not Add Up", proven="It is off.", amount=amount
    )


def test_a_broken_total_is_shown_on_the_report_that_printed_it():
    revision = dict(town="Tuao", year=2022, kind="Revision", status="Unresolved", title="Revised Assets")
    shown = lookPage.proven_errors([revision, broken("Tuao", 2022, 2022, "5.00"), broken("Tuao", 2021, 2022, "7.00")])
    assert list(shown) == [("Tuao", 2022)]
    titles = ["Total Assets Does Not Add Up in the 2021 Column", "Total Assets Does Not Add Up", "Revised Assets"]
    assert [error["title"] for error in shown["Tuao", 2022]] == titles


def test_large_proven_gaps_come_first_and_every_proven_gap_is_visited():
    records = json.loads((RESULTS / "whereToLook/leads.json").read_text(encoding="utf8"))
    quiet = [record for record in records if record["province"] == "Cagayan" and not record["places"]][:3]
    amounts = ("0.10", "900000.00", "108479294.21")
    found = [broken(record["town"], record["year"], record["year"], amount) for record, amount in zip(quiet, amounts, strict=True)]
    reports = lookPage.look_data(records, lookPage.proven_errors(found))
    order = {(report["town"], report["year"]): report["order"] for report in reports}
    small, large, largest = (order[record["town"], record["year"]] for record in quiet)
    assert (largest, large) == (0, 1)
    assert small == max(place for place in order.values() if place is not None)
    assert sum(place is not None for place in order.values()) == 3 + sum(bool(record["places"]) for record in records)
