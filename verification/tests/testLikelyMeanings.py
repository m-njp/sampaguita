import numpy as np

from sampaguita.model import likelyMeanings
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.jointReading import Joint
from sampaguita.reports.builders import newWorkbookPage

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
    workbook = dict(file="data/a b.xlsx", report=("Cagayan", "Sample", 2031), figures=[], broken=[], pages=[])
    plain = newWorkbookPage.parts_of(RECORD, [workbook], [])
    suggestion, *others = newWorkbookPage.parts_of(RECORD, [workbook | dict(likely=[LINE])], [])
    assert others == plain
    assert suggestion["name"] == "Likely Meanings"
    for text in ("Money in the bank", "Cash and cash equivalents", "BS, row 9", "a%20b.xlsx"):
        assert text in suggestion["body"]


def test_without_the_trained_models_the_saved_suggestions_stay(tmp_path, monkeypatch):
    monkeypatch.setattr(likelyMeanings, "ROOT", tmp_path)
    assert likelyMeanings.save() is None
    assert not likelyMeanings.can_suggest()
