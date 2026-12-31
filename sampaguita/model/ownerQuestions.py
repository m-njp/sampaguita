"""Questions for the owner and what becomes of the answers.

Two kinds. Meaning: the lines the reader is least sure about, where one answer teaches the most. Problem: a random
sample of COA's observations, so the owner's agreement can be reported as a rate. The page is never told the guess.
"""

import json
import random
from pathlib import Path

import numpy as np

from sampaguita.model.classNames import LABELS, NONE, PERFORMANCE, POSITION
from sampaguita.model.pageFiles import read_pages

READER = Path("artifacts/model/statementReader")
DEFINITIONS = Path("reference/accountDefinitions.json")
OBSERVATIONS = Path("reference/coaObservations.jsonl")
TYPES = Path("reference/observationTypes.json")
TYPED = Path("results/answerKey/observationTypes.json")
QUESTIONS = Path("results/answerKey/ownerQuestions.json")
GUESSES = Path("results/answerKey/ownerQuestionGuesses.json")
FEEDBACK = Path("reference/humanFeedback.jsonl")
MEANINGS = 40
PROBLEMS = 60
SEED = 20261231
AROUND = 4
REPORTS = "../../data/towns/"
NO_CAPTION = "(no caption)"
ACCOUNTS = {"position": POSITION, "performance": PERFORMANCE}
STATEMENTS = {"position": "Statement of Financial Position", "performance": "Statement of Financial Performance"}


def chances(logits, allowed):
    masked = np.where(allowed, logits.astype(np.float64), -np.inf)
    masked -= masked.max()
    values = np.exp(masked)
    return values / values.sum()


def doubt(logits, allowed):
    """How close the two best meanings are; 1 means the reader cannot tell them apart."""
    values = np.sort(chances(logits, allowed))[::-1]
    return float(1 - (values[0] - values[1]))


def shuffled(keys, name):
    out = list(keys)
    random.Random(f"{SEED}|{name}").shuffle(out)
    return out


def options(entries):
    return [dict(key=key, name=entry["name"], hint=entry["meanings"][0]) for key, entry in entries.items()]


def around(page, position, phrase):
    lines = []
    for other in range(max(0, position - AROUND), min(len(page["lines"]), position + AROUND + 1)):
        line = page["lines"][other]
        lines.append(dict(text=phrase if other == position else line["caption"], asked=other == position, heading=not line["amount"]))
    return lines


def meaning_candidates(pages, folds, root=READER):
    """Every scored line with its doubt: printed lines nobody labelled, and lines in wording the reader never trained on."""
    places = {line["id"]: (page, position) for page in pages for position, line in enumerate(page["lines"])}
    out = []
    for fold in folds:
        for name in ("oof", "reworded"):
            scores = np.load(root / f"{name}{fold}.npz")
            for row, logits, phrase in zip(scores["ids"], scores["logits"], scores["phrases"], strict=True):
                page, position = places[str(row)]
                line = page["lines"][position]
                printed = name == "oof"
                if (printed and (line["label"] or line["caption"] == NO_CAPTION)) or (not printed and not phrase):
                    continue
                allowed = np.array([label in (line["allowed"] or LABELS) for label in LABELS])
                caption = line["caption"] if printed else str(phrase)
                ranked = [LABELS[place] for place in np.argsort(-chances(logits, allowed)) if allowed[place]]
                out.append(dict(row=str(row), caption=caption, printed=printed, doubt=doubt(logits, allowed), ranked=ranked[:3]))
    return out, places


def meaning_questions(pages, folds, count=MEANINGS):
    candidates, places = meaning_candidates(pages, folds)
    definitions = json.loads(DEFINITIONS.read_text(encoding="utf8"))
    chosen, seen, perGuess = [], set(), {}
    for item in sorted(candidates, key=lambda item: (-item["doubt"], item["row"])):
        name = " ".join(item["caption"].lower().split())
        guess = item["ranked"][0]
        if name in seen or perGuess.get(guess, 0) >= max(3, count // 8):
            continue
        seen.add(name)
        perGuess[guess] = perGuess.get(guess, 0) + 1
        page, position = places[item["row"]]
        number = f"meaning|{item['row']}|{name}"
        chosen.append(
            (
                dict(
                    id=number,
                    kind="meaning",
                    title="What Does This Line Mean?",
                    place=STATEMENTS[page["role"]],
                    lines=around(page, position, item["caption"]),
                    choices=shuffled(dict.fromkeys([*item["ranked"], NONE]), number),
                    all=options({label: definitions[label] for label in (*ACCOUNTS[page["role"]], NONE)}),
                ),
                dict(item, kind="meaning", role=page["role"], guess=guess),
            )
        )
        if len(chosen) == count:
            break
    return chosen


def problem_questions(count=PROBLEMS):
    records = [json.loads(line) for line in OBSERVATIONS.read_text(encoding="utf8").splitlines()]
    types = json.loads(TYPES.read_text(encoding="utf8"))
    typed = json.loads(TYPED.read_text(encoding="utf8"))
    out = []
    for record in random.Random(SEED).sample(records, min(count, len(records))):
        guess = typed[record["id"]]
        out.append(
            (
                dict(
                    id=record["id"],
                    kind="problem",
                    title="What Is This Mainly About?",
                    place=f"{record['town']}, {record['year']}, page {record['page']}",
                    quote=record["quote"],
                    source=f"{REPORTS}{record['file']}#page={record['page']}",
                    choices=shuffled(guess["ranked"], record["id"]),
                    all=options(types),
                ),
                dict(kind="problem", guess=guess["type"], sure=guess["sure"]),
            )
        )
    return out


def build(folds=range(5)):
    pairs = meaning_questions(read_pages(), folds) + problem_questions()
    QUESTIONS.parent.mkdir(parents=True, exist_ok=True)
    QUESTIONS.write_text(json.dumps([question for question, _ in pairs], ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    guesses = {question["id"]: guess for question, guess in pairs}
    GUESSES.write_text(json.dumps(guesses, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return pairs


def take_answers(path):
    """Join the saved answers with what the model had guessed; later answers replace earlier ones for the same question."""
    guesses = json.loads(GUESSES.read_text(encoding="utf8"))
    kept = {}
    if FEEDBACK.exists():
        for line in FEEDBACK.read_text(encoding="utf8").splitlines():
            old = json.loads(line)
            kept[old["kind"], old.get("caption", old["id"])] = old
    for item in json.loads(Path(path).read_text(encoding="utf8")):
        guess = guesses.get(item["id"])
        if guess is None:
            raise ValueError(f"this answer belongs to no question: {item['id']}")
        record = dict(guess, id=item["id"], answer=item["answer"])
        kept[record["kind"], record.get("caption", record["id"])] = record
    FEEDBACK.write_text(
        "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in kept.values()), encoding="utf8", newline="\n"
    )
    return list(kept.values())


def agreement(records, kind):
    """How often the owner and the model agree, leaving out the questions the owner was not sure about."""
    judged = [record for record in records if record["kind"] == kind and record["answer"] != "not_sure"]
    return dict(answered=len(judged), agreed=sum(record["answer"] == record["guess"] for record in judged))
