"""Which kind of problem each COA observation describes, learned from written definitions and the owner's answers.

Step one compares each observation with the definition of every type. Step two learns the words of the clearest cases,
together with every answer the owner gave, and reads all observations again. No keyword is written into the code.
Qwen3-0.6B was tried first and rejected: it called nearly everything a broken rule, because COA always cites a rule.
"""

import json
from pathlib import Path

import numpy as np

OBSERVATIONS = Path("reference/coaObservations.jsonl")
TYPES = Path("reference/observationTypes.json")
FEEDBACK = Path("reference/humanFeedback.jsonl")
OUT = Path("results/answerKey/observationTypes.json")
CLEAREST = 40
OWNER_WEIGHT = 5.0


def owner_types(names):
    """Observation id to the type the owner chose."""
    if not FEEDBACK.exists():
        return {}
    answers = [json.loads(line) for line in FEEDBACK.read_text(encoding="utf8").splitlines()]
    return {answer["id"]: names.index(answer["answer"]) for answer in answers if answer["kind"] == "problem" and answer["answer"] in names}


def closeness(quotes, definitions):
    """Word features of the quotes, and how close each quote is to each definition compared with the average quote."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    words = TfidfVectorizer(
        ngram_range=(1, 2), min_df=3, max_df=0.4, sublinear_tf=True, stop_words="english", token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]+\b"
    )
    features = words.fit_transform(quotes)
    scores = (features @ words.transform(definitions).T).toarray()
    return features, scores - scores.mean(axis=0)


def learn(features, scores, known):
    """Chances per type, learned from the clearest cases of each type and from what the owner said."""
    from sklearn.linear_model import LogisticRegression

    ordered = np.sort(scores, axis=1)
    clear, best = ordered[:, -1] - ordered[:, -2], scores.argmax(axis=1)
    labels, weights = {}, {}
    for kind in range(scores.shape[1]):
        mine = np.flatnonzero(best == kind)
        for row in mine[np.argsort(-clear[mine])[:CLEAREST]]:
            labels[int(row)], weights[int(row)] = kind, 1.0
    for row, kind in known.items():
        labels[row], weights[row] = kind, OWNER_WEIGHT
    rows = sorted(labels)
    model = LogisticRegression(alpha=0.2, class_weight="balanced", max_iter=2000)
    model.fit(features[rows], [labels[row] for row in rows], sample_weight=[weights[row] for row in rows])
    chances = np.zeros(scores.shape)
    chances[:, model.classes_] = model.predict_proba(features)
    return chances


def choose():
    types = json.loads(TYPES.read_text(encoding="utf8"))
    names = list(types)
    records = [json.loads(line) for line in OBSERVATIONS.read_text(encoding="utf8").splitlines()]
    places = {record["id"]: position for position, record in enumerate(records)}
    definitions = [f"{entry['name']} {' '.join(entry['meanings'])}" for entry in types.values()]
    features, scores = closeness([record["quote"] for record in records], definitions)
    owner = owner_types(names)
    chances = learn(features, scores, {places[name]: kind for name, kind in owner.items()})
    out = {}
    for record, values in zip(records, chances, strict=True):
        ranked = [names[position] for position in np.argsort(-values)[:3]]
        chosen = names[owner[record["id"]]] if record["id"] in owner else ranked[0]
        out[record["id"]] = dict(type=chosen, sure=round(float(values.max()), 4), ranked=ranked, by_owner=record["id"] in owner)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf8", newline="\n")
    return out
