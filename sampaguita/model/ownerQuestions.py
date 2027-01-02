import json
import random
from pathlib import Path

OBSERVATIONS = Path("reference/coaObservations.jsonl")
TYPES = Path("reference/observationTypes.json")
TYPED = Path("results/answerKey/observationTypes.json")
QUESTIONS = Path("results/answerKey/ownerQuestions.json")
GUESSES = Path("results/answerKey/ownerQuestionGuesses.json")
FEEDBACK = Path("reference/humanFeedback.jsonl")
PROBLEMS = 60
SEED = 20261231
REPORTS = "../../data/towns/"


def shuffled(keys, name):
    out = list(keys)
    random.Random(f"{SEED}|{name}").shuffle(out)
    return out


def options(entries):
    return [dict(key=key, name=entry["name"], hint=entry["meanings"][0]) for key, entry in entries.items()]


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


def meaning_questions():
    if not (QUESTIONS.exists() and GUESSES.exists()):
        return []
    guesses = json.loads(GUESSES.read_text(encoding="utf8"))
    return [(question, guesses[question["id"]]) for question in json.loads(QUESTIONS.read_text(encoding="utf8")) if question["kind"] == "meaning"]


def build():
    pairs = meaning_questions() + problem_questions()
    QUESTIONS.parent.mkdir(parents=True, exist_ok=True)
    QUESTIONS.write_text(json.dumps([question for question, _ in pairs], ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    guesses = {question["id"]: guess for question, guess in pairs}
    GUESSES.write_text(json.dumps(guesses, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return pairs


def take_answers(path):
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
    judged = [record for record in records if record["kind"] == kind and record["answer"] != "not_sure"]
    return dict(answered=len(judged), agreed=sum(record["answer"] == record["guess"] for record in judged))
