from sampaguita.accounting import statementChecks, summaryGaps
from sampaguita.commands import cardReadings, liveWork
from sampaguita.model import summaryMentions, summaryRules
from sampaguita.model.matchingScores import decide


def line(caption, amount, row, fund="all", statement="performance", measure="amount", sheet="Performance"):
    return dict(
        town="Town",
        report_year=2020,
        hidden=False,
        caption=caption,
        line=caption.lower(),
        amount=amount,
        signed=amount,
        row=row,
        cell=f"D{row}",
        sheet=sheet,
        fund=fund,
        statement=statement,
        year=2020,
        measure=measure,
    )


def explained(summary, workbook, lines, lineName="expenses"):
    gap = dict(town="Town", reportYear=2020, year=2020, line=lineName, summary=summary, workbook=workbook, workbookPlace="Performance D5", nextSummary=None)
    return summaryGaps.explain(gap, summaryGaps.views_of({("Town", 2020): lines}, gap))


def test_missing_terms_are_found_and_a_wrong_gap_is_not():
    lines = [
        line("Current Operating Expenses", 500_000_000, 5),
        line("Surplus (Deficit) from Current Operation", 90_000_000, 6),
        line("Transfers to", 14_141_957, 7),
        line("Subsidy to", 5_950_011, 8),
        line("Loss on Sale", 1_505_073, 9),
    ]
    assert explained(514_141_957, 500_000_000, lines)[0] == summaryGaps.ONE_TERM
    answer, terms, _ = explained(500_000_000 + 14_141_957 + 5_950_011 + 1_505_073, 500_000_000, lines)
    assert answer == summaryGaps.THREE_TERMS and len(terms) == 3
    assert explained(537_654_321, 500_000_000, lines)[0] == summaryGaps.OPEN


def test_typing_slip_is_only_a_hint():
    answer, _, note = explained(512_345_678, 512_345_687, [line("Current Operating Expenses", 512_345_687, 5)])
    assert answer == summaryGaps.OPEN and "swapped" in note


def test_change_in_the_next_summary_needs_the_workbook_amount():
    gap = dict(summary=100, workbook=250, nextSummary=250)
    assert summaryGaps.corrected(gap, {})
    assert summaryGaps.corrected(gap | dict(nextSummary=100), {}) is None
    assert summaryGaps.corrected(gap | dict(nextSummary=260), {}) is None


def obligations(appropriation, allotment, obligation, balance):
    names = dict(appropriation=appropriation, allotment=allotment, obligation=obligation, balance=balance)
    return {name: line("Capital Outlay", amount, 9, statement="obligations", measure=name) for name, amount in names.items()}


def test_overspending_is_measured_against_the_higher_authority():
    key = "Town", 2020, "Obligations", 9
    within = {item["check"]: item["passed"] for item in statementChecks.obligation_rows(key, obligations(711_000, 60_211_000, 2_992_828, 57_218_172))}
    assert within == {statementChecks.BALANCE: True, statementChecks.WITHIN: True}
    over = {item["check"]: item["passed"] for item in statementChecks.obligation_rows(key, obligations(849_018, 849_018, 2_143_974, -1_294_956))}
    assert over == {statementChecks.BALANCE: True, statementChecks.WITHIN: False}


def test_only_pesos_count_as_amounts():
    page = dict(town="Town", year=2020, page=1, text="It covers 24,220 hectares and 42,754 people.\nIncome amounted to P124,964,047.95, which rose\nAssets 500,000.25 300,000.00 200,000.25")
    found = list(summaryMentions.read_mentions([page]))
    assert [mention["amount"] for mention in found] == [12_496_404_795, 50_000_025, 30_000_000]


def test_model_text_never_holds_an_amount():
    page = dict(town="Town", year=2020, page=1, text="Assets 563,412,180.60 424,961,248.90 138,450,931.70")
    for mention in summaryMentions.read_mentions([page]):
        assert "563" not in mention["text"] and "424" not in mention["text"]


def test_rules_read_a_listed_sentence():
    page = dict(town="Town", year=2020, page=1, text="assets, liabilities and government equity as of December 31, 2020, were P256,180,881.44,\nP65,043,917.39 and P191,136,964.05, with an increase")
    meanings = [summaryRules.meaning(mention) for mention in summaryMentions.read_mentions([page])]
    assert meanings == [summaryRules.ASSETS, summaryRules.LIABILITIES, summaryRules.EQUITY]


def test_lines_with_the_same_amount_share_their_certainty():
    import numpy as np

    place, sure = decide(np.array([5.0, 5.0, 1.0]), 0.0, [0, 0, 1])
    assert place in (0, 1) and sure > 0.95
    assert decide(np.array([0.1, 0.1]), 9.0, [0, 1])[0] is None


def test_live_page_refuses_other_files():
    assert liveWork.log_of("../../private-records/plan") is None
    assert liveWork.answer("/../run.py") is None


def test_the_card_is_slowing_down_only_when_it_says_active():
    cool = cardReadings.read_card("NVIDIA GeForce RTX 4050 Laptop GPU, 65.02, 99, 4986, 6141, 67.04, 19, Not Active, Not Active\n")
    assert cool == dict(name="RTX 4050", heat=65.02, room=19, busy=99, used=4986, total=6141, power=67.04, slowing=False)
    hot = cardReadings.read_card("NVIDIA L4, 88, 99, 4986, 23034, 67.04, [N/A], Active, Not Active")
    assert hot["name"] == "L4" and hot["slowing"] and hot["room"] is None
    assert cardReadings.read_card("NVIDIA L4, 50, 99, 4986, 23034, 67.04")["heat"] == 50
    assert cardReadings.read_card("NVIDIA L4, [N/A], 99, 4986, 23034, 67.04") is None
    assert cardReadings.read_card("NVIDIA-SMI has failed") is None


def test_heat_readings_are_taken_out_of_the_shown_output():
    text = 'step 1\nlive-card {"heat": 50, "moment": 7}\nstep 2\nlive-card {"heat": 5'
    shown = liveWork.shown_log(text)
    assert shown["text"] == 'step 1\nstep 2\nlive-card {"heat": 5'
    assert shown["card"] == dict(heat=50, moment=7) and shown["heat"] == [(7, 50)]


def test_colab_steps_are_recognised_by_their_command():
    assert liveWork.COLAB.search("wsl -d kali-linux -- colab exec -f train.py")
    assert liveWork.COLAB.search("wsl -- /usr/local/bin/colab status")
    assert not liveWork.COLAB.search("python prepare.py notes/colab.md google-colab-cli")


def performance_rows(*lines):
    return [dict(row=row, cell=f"E{row}", caption=caption, line=caption.lower(), amount=amount) for row, (caption, amount) in enumerate(lines, 1)]


def test_net_surplus_reads_amounts_under_less():
    key = ("Town", 2014, "IS", 2014, "E")
    lines = [
        ("Operating Income", "1000"),
        ("Financial Expenses", "10"),
        ("Income before Subsidies", "990"),
        ("Donations", "200"),
        ("Subsidies from other funds", "300"),
        ("Total", "500"),
    ]
    assert statementChecks.net_surplus(key, performance_rows(*lines, ("NET INCOME", "490")))["passed"]
    assert not statementChecks.net_surplus(key, performance_rows(*lines, ("NET INCOME", "470")))["passed"]
