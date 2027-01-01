"""Two models together: a line is only likely when both agree and the less sure one is sure enough."""

import numpy as np

from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.jointReading import NOTHING, Joint, lowest_bar

CASH, LAND = LABELS.index("cash"), LABELS.index("ppe")
ROW = dict(allowed=["cash", "ppe", NONE])


def leaning(label, lead):
    logits = np.zeros(len(LABELS))
    logits[label] = lead
    return logits


def answer(first, second, bar=1.0):
    return Joint([1.0, 1.0], bar).answers([ROW], (np.array([first]), np.array([second])))[0]


def test_both_models_must_choose_the_same_account():
    assert answer(leaning(CASH, 5), leaning(CASH, 5)) == "cash"
    assert answer(leaning(CASH, 9), leaning(LAND, 9)) is None


def test_the_less_sure_model_decides():
    assert answer(leaning(CASH, 9), leaning(CASH, 0.5)) is None


def test_none_and_labels_that_are_not_allowed_are_never_likely():
    assert answer(leaning(NOTHING, 9), leaning(NOTHING, 9)) is None
    outside = LABELS.index("liabilities")
    assert answer(leaning(outside, 9), leaning(outside, 9)) is None


def test_one_sure_mistake_keeps_the_bar_above_it():
    phrases = [f"phrase {number}" for number in range(400)]
    tops, wanted = np.full(400, CASH), np.full(400, CASH)
    sure = np.linspace(2, 4, 400)
    assert lowest_bar(phrases, tops, wanted, sure) == 2
    wanted[:50] = LAND
    assert lowest_bar(phrases, tops, wanted, sure) > sure[40]


def test_too_few_phrases_give_no_bar():
    assert lowest_bar(["one", "two"], [CASH, CASH], [CASH, CASH], [3.0, 4.0]) == np.inf
    assert lowest_bar([], [], [], []) == np.inf


def test_repeating_one_phrase_is_no_extra_evidence():
    assert lowest_bar(["same"] * 500, [CASH] * 500, [CASH] * 500, np.linspace(1, 2, 500)) == np.inf


def test_a_saved_bar_reads_back_the_same(tmp_path):
    Joint([2.0, 3.0], 0.75).save(tmp_path, decided="test")
    joint = Joint.load(tmp_path)
    assert (joint.usual, joint.bar) == ([2.0, 3.0], 0.75)
