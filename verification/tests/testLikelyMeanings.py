"""Suggested meanings reach the reports as suggestions only."""

import numpy as np

from sampaguita.model import likelyMeanings
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.jointReading import Joint
from sampaguita.reports.builders import lookPage

ROW = dict(allowed=["cash", "ppe", NONE])
RECORD = dict(province="Cagayan", town="Sample", year=2031, level="As Expected", places=[])
LINE = dict(book="b", sheet="BS", row="9", caption="Money in the bank", label="cash", file="data/a b.xlsx", province="Cagayan", town="Sample", year=2031)


def folds(*labels):
    scores = np.zeros((len(labels), 1, len(LABELS)))
    for fold, label in enumerate(labels):
        scores[fold, 0, LABELS.index(label)] = 9
    return scores


def test_every_fold_must_agree_on_a_new_workbook():
    joint, sure = Joint([1.0, 1.0], 1.0), folds(*["cash"] * 5)
    assert likelyMeanings.unanimous(joint, [ROW], sure, sure) == ["cash"]
    assert likelyMeanings.unanimous(joint, [ROW], sure, folds("cash", "cash", "cash", "cash", "ppe")) == [None]
    assert likelyMeanings.unanimous(joint, [ROW], *[folds("cash", "cash", "cash", "cash", NONE)] * 2) == [None]


def test_lines_with_a_known_meaning_never_reach_the_models():
    assert likelyMeanings.new([dict(ROW, id="b:0:b0:r1", label="cash", caption="Cash")], []) == []


def test_a_suggestion_changes_nothing_else_on_the_page():
    plain = lookPage.look_data([RECORD], {})[0]
    suggested = lookPage.look_data([RECORD], {}, likely=lookPage.likely_lines([LINE]))[0]
    assert suggested.pop("likely") == [
        dict(caption="Money in the bank", meaning="Cash and cash equivalents", where="2031 report, sheet BS, row 9", href="../../data/a%20b.xlsx")
    ]
    assert plain.pop("likely") == []
    assert suggested == plain


def test_without_the_trained_models_the_saved_suggestions_stay(tmp_path, monkeypatch):
    monkeypatch.setattr(likelyMeanings, "ROOT", tmp_path)
    assert likelyMeanings.save() is None
    assert not likelyMeanings.can_suggest()
