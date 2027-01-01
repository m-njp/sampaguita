"""The statement reader is believed only when it earned it, and may replace the deployed model only when every gate holds."""

import json

import numpy as np
import pytest

from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.pageFiles import PAGES, read_pages
from sampaguita.model.readerChallenges import (
    OUTSIDE,
    challenge_page,
    gates,
    own_scores,
    tally,
    torn_text,
)
from sampaguita.model.readerDecisions import Trust, accepted, phrase_bar


def sure_of(label, chance):
    values = np.full(len(LABELS), (1 - chance) / (len(LABELS) - 1))
    values[LABELS.index(label)] = chance
    return values


def test_the_bar_counts_phrases_and_not_rows():
    """A caption repeated 5,000 times is one piece of evidence, so it cannot buy trust for new wording."""
    repeated = [dict(phrase="cash", label="cash")] * 5000
    assert phrase_bar(repeated, np.array([sure_of("cash", 0.999)] * 5000)) == 1.0
    many = [dict(phrase=f"phrase {number}", label="cash") for number in range(400)]
    assert phrase_bar(many, np.array([sure_of("cash", 0.99)] * 400)) == pytest.approx(0.99)


def test_the_bar_rises_above_confident_mistakes():
    rows = [dict(phrase=f"phrase {number}", label="cash") for number in range(400)]
    rows += [dict(phrase=f"wrong {number}", label=NONE) for number in range(20)]
    chances = [sure_of("cash", 0.99)] * 400 + [sure_of("cash", 0.95)] * 20
    assert phrase_bar(rows, np.array(chances)) == pytest.approx(0.99)


@pytest.mark.parametrize(
    ("decision", "answer"),
    [
        (dict(ood=False, cls="cash", sure=True), "cash"),
        (dict(ood=False, cls="cash", sure=False), None),
        (dict(ood=True, cls="cash", sure=True), None),
        (dict(ood=False, cls=None, sure=True), None),
        (dict(ood=False, cls=NONE, sure=False), NONE),
    ],
)
def test_only_a_sure_and_ordinary_reading_is_accepted(decision, answer):
    assert accepted(decision) == answer


def test_unusual_scores_are_set_aside():
    rows = [
        dict(phrase=f"{label} {number}", label=label, allowed=["cash", "ppe", NONE], group=f"town{number % 9}", fold=0)
        for label in ("cash", "ppe", NONE)
        for number in range(200)
    ]
    chooser = np.random.default_rng(1)
    logits = chooser.normal(0, 0.3, (len(rows), len(LABELS)))
    for position, row in enumerate(rows):
        logits[position, LABELS.index(row["label"])] += 12
    trust = Trust().fit(rows, logits)
    flat = np.zeros((1, len(LABELS)))
    [usual], [strange] = trust.decide(rows[:1], logits[:1], [0]), trust.decide(rows[:1], flat, [0])
    assert accepted(usual) == "cash" and strange["ood"] and accepted(strange) is None


def test_a_torn_caption_keeps_its_other_half_on_the_page():
    page = dict(id="p", lines=[dict(id="a", caption="Cash", section="assets"), dict(id="b", caption="Total Assets", section="assets")])
    row = dict(id="x", host="b", prompt="Above: Cash [amount] | Total [text-only]\nRow: Assets\nBelow: (end of statement)")
    assert [line["caption"] for line in challenge_page(row, page)["lines"]] == ["Cash", "Total", "Assets"]
    assert torn_text(row["prompt"], "Below", 0) is None and page["lines"][1]["caption"] == "Total Assets"


def test_scores_come_from_the_fold_that_never_saw_the_town():
    scores = dict(ids=np.array(["b", "a"]), logits=np.arange(20.0).reshape(5, 2, 2))
    assert own_scores([dict(id="a", fold=3)], scores).tolist() == [[14.0, 15.0]]
    assert own_scores([dict(id="a", fold=None)], scores).shape == (5, 1, 2)


def test_lines_that_share_an_id_keep_their_own_scores_and_missing_ones_stop_the_run():
    logits = np.full((5, 2, 2), np.nan)
    logits[1, 0], logits[4, 1] = (1, 2), (3, 4)
    scores = dict(ids=np.array(["a", "a"]), logits=logits)
    assert own_scores([dict(id="a", fold=1), dict(id="a", fold=4)], scores).tolist() == [[1.0, 2.0], [3.0, 4.0]]
    with pytest.raises(ValueError, match="1 lines have no score"):
        own_scores([dict(id="a", fold=2)], scores)


def test_wrong_acceptances_and_silence_are_counted_apart():
    rows = [dict(kind="k", expect=expect) for expect in ("cash", "cash", "cash", NONE, NONE)]
    assert tally(rows, ["cash", None, NONE, NONE, "ppe"])["k"] == {
        "lines": 5,
        "accepted right": 1,
        "accepted wrong": 1,
        "account called none": 1,
    }


def test_one_more_wrong_acceptance_closes_the_gate():
    count = {"accepted right": 9, "accepted wrong": 1}
    same = dict(reader={"k": dict(count, **{"accepted right": 20})}, deployed={"k": count})
    worse = dict(reader={"k": {"accepted wrong": 2}}, deployed={"k": count})
    printed = dict(reader={"k": {"accepted wrong": 0}})
    assert all(gates(dict(printed=printed, wording=same))["no_more_wrong_acceptances"].values())
    assert not gates(dict(printed=printed, wording=same, ood=worse))["no_more_wrong_acceptances"]["ood"]


@pytest.mark.skipif(not PAGES.exists(), reason="pages are built by run.py reader-pages")
def test_no_amount_ever_reaches_the_reader():
    pages = read_pages()
    assert {key for page in pages for line in page["lines"] for key in line} == {"id", "caption", "amount", "level", "section", "allowed", "label"}
    assert all(isinstance(line["amount"], bool) for page in pages for line in page["lines"])
    towns = {}
    for page in pages:
        assert towns.setdefault(page["group"], page["fold"]) == page["fold"]


@pytest.mark.parametrize("path", OUTSIDE.values())
def test_outside_answers_are_accounts_the_line_may_hold(path):
    for page in json.loads(path.read_text(encoding="utf8")):
        assert page["url"].startswith("https://")
        assert all(line["label"] in (None, *line["allowed"]) for line in page["lines"] if line["amount"])
