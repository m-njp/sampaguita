"""The gates a model trained on more wording must pass, measured against the one in use.

Every line is answered by the fold that never saw its town. The sealed final test joins only with final=True, once.
"""

import json
from pathlib import Path

import numpy as np

from sampaguita.model import mondrianConformal, wordingRows
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.likelyAnswers import Likely, tally
from sampaguita.model.readerChallenges import (
    DEPLOYED,
    FOLDER,
    RECORDED,
    audited,
    classifier_answers,
    own_scores,
    read_rows,
    write_rows,
)
from sampaguita.model.statementWording import SPLITS

OUT = Path("results/newWording/gates.json")
FINAL = Path("reference/wordingTestFinal.json")
NAMED_BEFORE = 73
CLEARLY_MORE = 2 * NAMED_BEFORE
MOST_WRONG = 0.01
AUDITED_TODAY = {"correct": 298, "correct abstention": 10}


def challenges(root, final=False):
    """Every test line by the name of its test, each with the account it should get."""
    out = {name: read_rows(FOLDER / f"{name}.jsonl") for name in (*RECORDED, "wording")}
    out["bank"] = [dict(row, expect=row["label"]) for row in read_rows(root / wordingRows.FOLDER / "rows.jsonl")]
    if final:
        plain = [row for row in read_rows(wordingRows.PLAIN) if row["label"]]
        out = {"final": [dict(row, expect=row["label"]) for row in wordingRows.reworded_rows(list(wordingRows.phrases_of(wordingRows.load(FINAL))), plain)]}
    return {name: [dict(row, id=f"{name}|{row['id']}") for row in rows] for name, rows in out.items()}


def folder(root, final):
    return root / ("gatesFinal" if final else "gates")


def build(root, final=False):
    rows = [row for found in challenges(root, final).values() for row in found]
    write_rows(folder(root, final) / "rows.jsonl", rows)
    return len(rows)


def follows_words(rows, logits):
    """First choices that follow the phrase on lines where another account belongs."""
    chosen = [position for position, row in enumerate(rows) if row["place"] != row["label"]]
    tops = np.where(mondrianConformal.allowed_mask(rows), logits, -np.inf).argmax(1)
    return dict(lines=len(chosen), right=sum(LABELS[tops[position]] == rows[position]["label"] for position in chosen))


def count(tallies, field):
    return sum(kind[field] for kind in tallies.values())


def answer(root, final=False):
    """Both models on every test: what the deployed rules accept, and what the new model would call likely."""
    likely, out = Likely.fit(root), {}
    scores = {name: dict(np.load(folder(root, final) / f"{name}.npz")) for name in ("new", "deployed")}
    for name, rows in challenges(root, final).items():
        mine = {model: own_scores(rows, arrays) for model, arrays in scores.items()}
        every = np.full((SPLITS, *mine["new"].shape), np.nan)
        every[[row["fold"] for row in rows], np.arange(len(rows))] = mine["new"]
        out[name] = dict(likely=tally(rows, likely.answers(rows, every)))
        for model, place in (("new", root), ("deployed", DEPLOYED)):
            accepted = classifier_answers(rows, scores[model], place)
            out[name][model] = tally(rows, [(None if found == NONE else found, 1.0) for found in accepted])
        if "place" in rows[0]:
            out[name]["follows_words"] = {model: follows_words(rows, logits) for model, logits in mine.items()}
    return dict(bar=likely.bar, tests=out)


def inside_extraction(root):
    from sampaguita.model.developmentRun import learned_layer
    from sampaguita.model.trainingRows import read

    decisions, report = learned_layer("qwen", read(root / "rows.jsonl"), root=root, sectionHead=True)
    return audited(decisions, report["risk"]["eligible"])


def gates(tests, extraction, final=None):
    """Two separate verdicts: may the new model say likely, and may it replace the deployed one."""
    reworded = {model: tests["wording"][model]["accounts"]["right"] for model in ("likely", "new", "deployed")}
    words = tests["bank"]["follows_words"]
    likely = dict(
        no_nonsense_accepted=count(tests["ood"]["likely"], "wrong") == 0,
        names_clearly_more=reworded["likely"] >= CLEARLY_MORE,
    )
    if final:
        accepted = count(final["likely"], "right") + count(final["likely"], "wrong")
        likely["final_test_at_most_1_in_100_wrong"] = accepted > 0 and count(final["likely"], "wrong") <= MOST_WRONG * accepted
    replace = dict(
        highlights=extraction["highlights"]["correct"] == 330 and extraction["highlights"]["wrong"] == 0,
        audited_as_good_as_today=extraction["answer_key"] == AUDITED_TODAY,
        no_more_wrong_acceptances=all(count(tests[name]["new"], "wrong") <= count(tests[name]["deployed"], "wrong") for name in RECORDED),
        accepts_more_reworded_lines=reworded["new"] > reworded["deployed"] and count(tests["wording"]["new"], "wrong") == 0,
        follows_the_words=words["new"]["right"] >= words["deployed"]["right"],
    )
    return dict(likely=likely, replace=replace)


def judge(root, final=False):
    """Without the final test first; with it, only the line for the final test is added to the saved record."""
    if final:
        record = json.loads(OUT.read_text(encoding="utf8"))
        if "final" in record:
            raise SystemExit("The final test was used already. It counts only once.")
        record["final"] = answer(root, final=True)["tests"]["final"]
    else:
        record = dict(model=root.as_posix(), **answer(root), extraction=inside_extraction(root))
    record["gates"] = gates(record["tests"], record["extraction"], record.get("final"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return record
