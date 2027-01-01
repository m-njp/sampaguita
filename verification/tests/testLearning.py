"""Learning from wording, COA's observations and the owner: nothing leaks between folds, and answers land where they should."""

import json
import random
from collections import Counter

import numpy as np
import pytest

from sampaguita.accounting.townHistory import ACCOUNTS, held_out_scores
from sampaguita.model import ownerQuestions, statementWording
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.observationTypes import OBSERVATIONS, closeness, learn
from sampaguita.model.statementWording import SPLITS, Wording, misplaced, norm, reworded, with_feedback
from sampaguita.pdfReview.auditObservations import observations
from sampaguita.reports.builders.answerKeyReport import independent, overlap, same_amounts
from sampaguita.reports.builders.questionPage import render, with_questions

PAGE = dict(
    id="page",
    role="position",
    lines=[
        dict(id="a", caption="Current Assets", amount=False, level="heading", section="assets", allowed=None, label=None),
        dict(id="b", caption="Cash", amount=True, level="leaf", section="assets", allowed=["cash", "none"], label="cash"),
        dict(id="c", caption="Prepayments", amount=True, level="leaf", section="assets", allowed=["cash", "none"], label="none"),
    ],
)


@pytest.fixture
def answers(tmp_path, monkeypatch):
    path = tmp_path / "answers.jsonl"
    monkeypatch.setattr(statementWording, "FEEDBACK", path)
    return lambda *records: path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf8")


def test_the_wording_bank_is_clean():
    bank = json.loads(statementWording.WORDING.read_text(encoding="utf8"))
    phrases = Counter(norm(phrase) for group in bank["accounts"].values() for phrase in group)
    assert set(bank["accounts"]) == set(LABELS) - {NONE}
    assert not [phrase for phrase, count in phrases.items() if count > 1]
    assert not set(phrases) & {norm(phrase) for group in bank["other_lines"].values() for phrase in group}


@pytest.mark.parametrize("fold", range(SPLITS))
def test_a_fold_never_trains_on_its_test_phrases(answers, fold):
    learned, tested = Wording(fold, heldOut=False), Wording(fold, heldOut=True)
    for label in learned.accounts:
        assert tested.accounts[label] and not set(learned.accounts[label]) & set(tested.accounts[label])


def test_rewording_keeps_labels_and_never_adds_amounts(answers):
    out = reworded(PAGE, Wording(0, heldOut=False), random.Random(1), 1.0, 1.0)
    assert [line["label"] for line in out["lines"]] == [None, "cash", "none"]
    assert out["lines"][1]["caption"] != "Cash" and PAGE["lines"][1]["caption"] == "Cash"
    assert not any(any(letter.isdigit() for letter in line["caption"]) for line in out["lines"])


def test_a_misplaced_phrase_brings_its_own_label(answers):
    wording = Wording(0, heldOut=False)
    meaning = {norm(phrase): label for label, phrases in wording.accounts.items() for phrase in phrases}
    page = dict(PAGE, lines=[dict(line, allowed=["cash", "receivable", "none"]) for line in PAGE["lines"]])
    for seed in range(20):
        for before, line in zip(page["lines"], misplaced(page, wording, random.Random(seed), rate=1.0)["lines"], strict=True):
            if not before["amount"]:
                assert line == before
            else:
                assert line["label"] in line["allowed"] and line["label"] == meaning.get(norm(line["caption"]), NONE)


def test_every_everyday_line_is_held_out_once(answers):
    held = [phrase for fold in range(SPLITS) for phrase in Wording(fold, heldOut=True).everyday]
    assert sorted(held) == sorted(json.loads(statementWording.EVERYDAY.read_text(encoding="utf8"))) and len(set(held)) == len(held)
    assert not set(Wording(0, heldOut=False).everyday) & set(Wording(0, heldOut=True).everyday)


def test_the_owner_overrules_the_wording_bank(answers):
    phrase = Wording(0, heldOut=False).accounts["cash"][0]
    answers(dict(kind="meaning", row="b", caption=phrase, printed=False, role="position", guess="cash", answer="receivable"))
    learned = Wording(0, heldOut=False)
    assert phrase not in learned.accounts["cash"] and phrase in learned.accounts["receivable"]
    assert learned.rejected == {norm(phrase): "cash"}
    assert all(phrase not in Wording(fold, heldOut=True).accounts["cash"] for fold in range(SPLITS))


def test_an_answer_about_a_printed_line_becomes_its_label(answers):
    answers(
        dict(kind="meaning", row="c", caption="Prepayments", printed=True, role="position", guess="none", answer="cash"),
        dict(kind="meaning", row="b", caption="Cash", printed=True, role="position", guess="cash", answer="not_sure"),
    )
    [page] = with_feedback([PAGE])
    assert (page["lines"][2]["label"], page["lines"][2]["rejected"]) == ("cash", "none")
    assert page["lines"][1] == PAGE["lines"][1]


def test_answers_join_their_question_and_strangers_are_refused(tmp_path, monkeypatch):
    for name in ("GUESSES", "FEEDBACK"):
        monkeypatch.setattr(ownerQuestions, name, tmp_path / name)
    (tmp_path / "GUESSES").write_text(json.dumps({"x": dict(kind="problem", guess="procurement", sure=0.9)}), encoding="utf8")
    saved = tmp_path / "saved.json"
    for answer in ("collections", "procurement"):
        saved.write_text(json.dumps([dict(id="x", answer=answer)]), encoding="utf8")
        records = ownerQuestions.take_answers(saved)
    assert ownerQuestions.agreement(records, "problem") == dict(answered=1, agreed=1)
    saved.write_text(json.dumps([dict(id="y", answer="collections")]), encoding="utf8")
    with pytest.raises(ValueError, match="no question"):
        ownerQuestions.take_answers(saved)


def test_the_page_never_shows_the_guess():
    question = dict(id="x", kind="problem", title="What?", place="Buguey, 2019", quote="A </script> trap – kept", choices=["a"], all=[dict(key="a", name="A", hint="")])
    page = with_questions(render([question]), [question])
    assert "guess" not in page and "A </script> trap" not in page and "trap – kept" in page


def test_observation_types_are_learned_from_definitions_and_the_owner():
    names = ("alpha", "beta", "gamma", "delta", "omega")
    quotes = [f"cash advances officer {name} liquidated" for name in names]
    quotes += [f"nursery seedlings {name} withered planting" for name in names]
    quotes += [f"vehicle insurance {name} expired registration" for name in names]
    features, scores = closeness(quotes, ["cash advances liquidated", "nursery seedlings withered", "vehicle insurance expired"])
    assert learn(features, scores, {}).argmax(axis=1).tolist() == [0] * 5 + [1] * 5 + [2] * 5
    taught = learn(features, scores, dict.fromkeys(range(5, 8), 0))
    assert taught[5:8].argmax(axis=1).tolist() == [0] * 3


def test_observations_are_quoted_word_for_word():
    text = (
        "Summary of Significant Audit Observations and Recommendations\n"
        "1. Cash advances totaling P1,000.00 remained unliquidated at year-end, contrary to the rules.\n"
        "We recommended that Management require liquidation.\n"
        "2. The reciprocal accounts between the General Fund and the Trust Fund do not reconcile.\n"
        "We recommended that the Accountant reconcile them.\n"
    )
    found = observations([dict(town="Sample", year=2020, file="sample.pdf", page=1, text=text)])
    assert [record["amounts"] for record in found] == [["1000.00"], []]
    assert all(" ".join(record["quote"].split()) in " ".join(text.split()) for record in found)


def test_saved_observations_have_unique_ids_and_sources():
    records = [json.loads(line) for line in OBSERVATIONS.read_text(encoding="utf8").splitlines()]
    assert len(records) == len({record["id"] for record in records}) > 1450
    assert all(record["file"].endswith(".pdf") and record["page"] >= 1 for record in records)


def test_town_history_notices_an_account_that_moved():
    chooser = random.Random(3)
    base = dict(cash=30, receivable=20, inventories=5, ppe=45, trust_liabilities=10, current_liabilities=20, noncurrent_liabilities=5)
    base |= dict(equity=65, assets=100, revenue=100, tax=10, personnel=40, mooe=30, noncash_expenses=5, transfer_in=4, transfer_out=6)
    panel = {
        (f"town{town}", year): {account: amount * chooser.uniform(0.95, 1.05) for account, amount in base.items()}
        for town in range(12)
        for year in range(2015, 2021)
    }
    moved = held_out_scores(panel, lambda amounts: dict(amounts, personnel=amounts["mooe"], mooe=amounts["personnel"]))
    clean = held_out_scores(panel)
    assert np.mean([moved[key]["score"] > clean[key]["score"] for key in clean]) > 0.95
    assert Counter(name for item in moved.values() for name in item["accounts"]).most_common(1)[0][0] in ("personnel", "mooe")
    assert set(ACCOUNTS) >= {name for item in clean.values() for name in item["accounts"]}


def test_agreement_with_coa_is_measured_against_chance():
    universe = {(f"town{number}", year) for number in range(20) for year in (2020, 2021)}
    observed = {(f"town{number}", year) for number in range(5) for year in (2020, 2021)}
    real = overlap(observed, observed, universe, shuffles=400)
    blind = overlap({(f"town{number}", 2020) for number in (0, 6, 9, 12)}, observed, universe, shuffles=400)
    assert (real["rate"], real["by_chance"]) == (1.0, pytest.approx(0.25, abs=0.03)) and real["chance_of_this_or_more"] < 0.01
    assert blind["rate"] == 0.25 and blind["chance_of_this_or_more"] > 0.5


def test_findings_taken_from_coa_are_not_counted_as_agreement():
    own = dict(town="A", year=2020, kind="Workbook Check", title="Gap", amount="1500.25")
    quoted = dict(own, kind="Fund Transfer")
    assert independent([own, quoted]) == [own]
    observed = [dict(id="o", town="A", year=2021, amounts=["1500.25"]), dict(id="p", town="B", year=2020, amounts=["1500.25"])]
    assert [match["observation"] for match in same_amounts([own], observed)] == ["o"]
    assert not same_amounts([dict(own, amount="10.00")], [dict(observed[0], amounts=["10.00"])])
