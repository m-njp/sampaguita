"""Lines in new wording: what may be learned from, and when the model may say "likely"."""

import hashlib
from collections import defaultdict
from pathlib import Path

import numpy as np

from sampaguita.model import wordingGates, wordingRows
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.likelyAnswers import Likely, tally
from sampaguita.model.semanticAugmentation import GLOSSES
from sampaguita.model.statementWording import SPLITS, norm


def phrases(name):
    return {norm(phrase) for phrase, _, _ in wordingRows.phrases_of(wordingRows.load(f"reference/{name}.json"))}


def line(ident, label, fold, role="position", caption="Total Assets"):
    return dict(id=ident, label=label, fold=fold, role=role, caption=caption, allowed=list(LABELS), prompt=f"Statement: x\nRow: {caption}")


def scored(**logits):
    values = np.zeros(len(LABELS))
    for label, value in logits.items():
        values[LABELS.index(label)] = value
    return values


def test_the_final_test_is_the_one_written_before_the_training():
    digest = hashlib.sha256(Path("reference/wordingTestFinal.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert digest == "fe0ff270d67a710d2b621aaa0c393ab7f4d4b9ecd30ffe85fe9252ed5db948a9"


def test_no_phrase_of_the_final_test_was_known_before():
    final = phrases("wordingTestFinal")
    assert len(final) == 112
    assert not final & (phrases("wordingBank") | phrases("wordingTest"))
    assert not final & {norm(phrase) for block in GLOSSES for phrase in block.split("|")}
    assert final <= wordingRows.sealed_phrases()


def test_a_phrase_is_only_taught_on_lines_of_its_own_fold():
    rows = [line(f"{label}{fold}{number}", label, fold) for label in ("assets", NONE) for fold in range(SPLITS) for number in range(8)]
    taught = [(f"All that is owned {position}", "assets", None) for position in range(7)] + [("Goats", NONE, "position"), ("Parking", NONE, "performance")]
    out = wordingRows.reworded_rows(taught, rows)
    folds = defaultdict(set)
    for row in out:
        folds[row["phrase"]].add(row["fold"])
        assert row["prompt"].endswith(f"Row: {row['caption']}")
    assert all(len(found) == 1 for found in folds.values())
    assert folds["all that is owned 6"] == {1}
    assert "parking" not in folds
    assert len({row["id"] for row in out}) == len(out)


def test_the_place_of_a_line_never_gives_its_meaning_away():
    """Phrases also stand where they do not belong, or the model learns the neighbours and not the words."""
    rows = [line(f"{label}{fold}{number}", label, fold) for label in ("assets", "cash", NONE) for fold in range(SPLITS) for number in range(8)]
    out = wordingRows.reworded_rows([("All that is owned", "assets", None), ("Goats", NONE, "position")], rows)
    places = defaultdict(list)
    for row in out:
        places[row["phrase"]].append(row["place"])
        assert row["label"] == ("assets" if row["phrase"] == "all that is owned" else NONE)
    assert sorted(places["all that is owned"]) == ["assets"] * 3 + ["cash"] * 3
    assert places["goats"].count(NONE) == 2 and len(places["goats"]) == 4


def test_held_out_phrases_leave_the_files_of_the_printed_lines(tmp_path, monkeypatch):
    printed = [line(f"row{fold}", "assets", fold) for fold in range(SPLITS)]
    taught = [dict(wordingRows.on_line("All that is owned", "assets", printed[2]))]
    monkeypatch.setattr(wordingRows, "PLAIN", tmp_path / "plain.jsonl")
    wordingRows.write_rows(tmp_path / "plain.jsonl", printed)
    wordingRows.write_rows(tmp_path / "trainingRows.jsonl", printed + taught)
    for fold in range(SPLITS):
        held = [row["id"] for row in printed + taught if row["fold"] == fold]
        for name in ("oof", "oof_sec"):
            np.savez(tmp_path / f"{name}{fold}.npz", ids=np.array(held), logits=np.stack([scored(assets=9)] * len(held)))
    assert wordingRows.separate(tmp_path) == 1
    assert np.load(tmp_path / "oof2.npz")["ids"].tolist() == ["row2"]
    moved = np.load(tmp_path / wordingRows.FOLDER / "scores.npz")["logits"]
    assert moved.shape == (SPLITS, 1, len(LABELS)) and moved[2, 0].max() == 9 and np.isnan(moved[0]).all()
    assert len(wordingRows.read_rows(tmp_path / "rows.jsonl")) == SPLITS


def test_a_name_beside_an_account_code_is_a_detail_and_not_a_total():
    figures = [dict(code="5-01-01-010", line="Credit Salaries and Wages Regular", town=town) for town in "ABC"]
    figures += [dict(code="1-03-01-010", line="Receivable", town=town) for town in "ABC"]
    figures += [dict(code="5-02-01-010", line="Travel", town="A")]
    assert wordingRows.details(figures, {"receivable accounts"}) == [("salaries and wages regular", NONE, "performance")]


def test_likely_needs_a_usual_line_and_a_sure_answer():
    likely = Likely([1.0] * SPLITS, [0.0] * SPLITS, bar=0.9)
    rows = [line("sure", "assets", 0), line("unsure", "assets", 0), line("other", NONE, 0)]
    logits = np.stack([[scored(assets=12), scored(assets=1), scored(**{NONE: 12})]] * SPLITS)
    assert [answer for answer, _ in likely.answers(rows, logits)] == ["assets", None, None]
    strict = Likely([1.0] * SPLITS, [-99.0] * SPLITS, bar=0.9)
    assert [answer for answer, _ in strict.answers(rows, logits)] == [None, None, None]
    withoutBar = Likely([1.0] * SPLITS, [0.0] * SPLITS)
    assert [answer for answer, _ in withoutBar.answers(rows, logits * 99)] == [None, None, None]


def verdicts(nonsense=0, named=300, strict=(200, 73), reworded=0, follows=(170, 115), silent=10, final=None):
    def lines(right=0, wrong=0):
        return dict(accounts=dict(lines=528, right=right, wrong=wrong))

    tests = {name: dict(new=lines(), deployed=lines(), likely=lines(wrong=nonsense)) for name in wordingGates.RECORDED}
    tests["wording"] = dict(likely=lines(named), new=lines(strict[0], reworded), deployed=lines(strict[1]))
    tests["bank"] = dict(follows_words={model: dict(right=right) for model, right in zip(("new", "deployed"), follows, strict=True)})
    extraction = dict(highlights=dict(correct=330, wrong=0), answer_key={"correct": 298, "correct abstention": silent})
    return wordingGates.gates(tests, extraction, final and dict(likely=lines(*final)))


def test_each_wording_gate_can_refuse_on_its_own():
    assert all(all(group.values()) for group in verdicts(final=(200, 2)).values())
    refused = {
        "no_nonsense_accepted": verdicts(nonsense=1),
        "names_clearly_more": verdicts(named=145),
        "final_test_at_most_1_in_100_wrong": verdicts(final=(200, 3)),
        "audited_as_good_as_today": verdicts(silent=9),
        "accepts_more_reworded_lines": verdicts(reworded=1),
        "follows_the_words": verdicts(follows=(114, 115)),
    }
    for name, found in refused.items():
        assert [gate for group in found.values() for gate, passed in group.items() if not passed] == [name]


def test_a_model_that_names_nothing_fails_the_final_test():
    assert not verdicts(final=(0, 0))["likely"]["final_test_at_most_1_in_100_wrong"]


def test_a_tally_keeps_accounts_and_other_lines_apart():
    rows = [dict(expect="assets"), dict(expect="assets"), dict(expect=NONE), dict(expect=None)]
    answers = [("assets", 1.0), ("cash", 1.0), ("cash", 1.0), (None, 0.2)]
    assert tally(rows, answers) == {
        "accounts": dict(lines=2, right=1, wrong=1),
        "other lines": dict(lines=2, right=0, wrong=1),
    }
