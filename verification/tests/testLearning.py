import json
import random
from collections import Counter

import numpy as np
import pytest

from sampaguita.accounting.townHistory import ACCOUNTS, held_out_scores
from sampaguita.model import ownerQuestions
from sampaguita.model.observationTypes import OBSERVATIONS, closeness, learn
from sampaguita.pdfReview.auditObservations import observations
from sampaguita.reports.builders.answerKeyReport import independent, overlap, same_amounts
from sampaguita.reports.builders.questionPage import render


def test_new_questions_keep_the_saved_statement_lines(tmp_path, monkeypatch):
    line = dict(id="meaning|one", kind="meaning", title="What Does This Line Mean?")
    for name, content in (("QUESTIONS", [line, dict(id="old", kind="problem")]), ("GUESSES", {line["id"]: dict(kind="meaning", guess="cash"), "old": {}})):
        monkeypatch.setattr(ownerQuestions, name, tmp_path / name)
        (tmp_path / name).write_text(json.dumps(content), encoding="utf8")
    monkeypatch.setattr(ownerQuestions, "problem_questions", lambda: [(dict(id="new", kind="problem"), dict(guess="collections"))])
    assert [question["id"] for question, _ in ownerQuestions.build()] == [line["id"], "new"]
    assert set(json.loads((tmp_path / "GUESSES").read_text(encoding="utf8"))) == {line["id"], "new"}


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
    page = render([question])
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
