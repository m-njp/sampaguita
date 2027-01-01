"""What the lines Sampaguita could not read likely mean, for a person to check.

Only lines without a known meaning are suggested. A suggestion is never a finding, never part of a total and never
counted as read. Workbooks already on this computer were scored by the fold that never saw their town. A new workbook is
scored by all five folds, and every fold must give the same answer.
"""

import json
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

import numpy as np

from sampaguita.facts import figureStore
from sampaguita.model.classNames import NONE
from sampaguita.model.jointReading import ROOT, Joint
from sampaguita.model.readerChallenges import DEPLOYED, classifier_answers, read_rows, write_rows
from sampaguita.model.statementWording import SPLITS

READER = Path("artifacts/model/readerPlaced")
CLASSIFIER = Path("artifacts/model/mixedWording")
NEURAL = Path(".venv-neural/Scripts/python.exe")
OUT = Path("results/whereToLook/likelyMeanings.json")


def suggestion(row, label):
    return dict(book=row["book"][:12], sheet=row["sheet"].strip(), row=row["row"], caption=" ".join(row["caption"].split()), label=label)


def held_out(root, rows):
    """Each row's scores from the fold that never saw its town."""
    found = {}
    for fold in range(SPLITS):
        saved = np.load(root / f"oof{fold}.npz")
        found.update(zip(map(str, saved["ids"]), saved["logits"], strict=True))
    return np.array([found[row["id"]] for row in rows], dtype=float)


def known():
    """Suggestions for the workbooks on this computer, where the model in use leaves the line blank."""
    rows = [row for row in read_rows(DEPLOYED / "rows.jsonl") if row["label"] is None and row["caption"]]
    answers = Joint.load().answers(rows, (held_out(READER, rows), held_out(CLASSIFIER, rows)))
    own = held_out(DEPLOYED, rows)
    today = classifier_answers(rows, dict(ids=[row["id"] for row in rows], logits=np.broadcast_to(own, (SPLITS, *own.shape))), DEPLOYED)
    return [suggestion(row, answer) for row, answer, read in zip(rows, answers, today, strict=True) if answer and read in (None, NONE)]


def reports(store=figureStore.STORE):
    """The report each workbook belongs to, by the short name of the workbook."""
    with closing(sqlite3.connect(store)) as database:
        sheets = database.execute("select distinct book, file, province, town, report_year from sheets")
        return {book: dict(file=file, province=province, town=town, year=int(year)) for book, file, province, town, year in sheets}


def save():
    """Keep the suggestions for the first page. Without the trained models the last saved ones stay."""
    if not (ROOT / "bar.json").exists():
        return None
    places = reports()
    found = [line | places[line["book"]] for line in known()]
    OUT.write_text(json.dumps(found, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return found


def unanimous(joint, rows, reader, classifier):
    """The account every fold calls likely, or None as soon as one fold stays silent or disagrees."""
    votes = [joint.answers(rows, pair) for pair in zip(reader, classifier, strict=True)]
    return [answers[0] if len(set(answers)) == 1 else None for answers in zip(*votes, strict=True)]


def stacked(path, rows):
    """Scores of a new workbook as (fold, row, label), in the order of the rows."""
    saved = np.load(path)
    places = {str(name): position for position, name in enumerate(saved["ids"])}
    return np.asarray(saved["logits"], dtype=float)[:, [places[row["id"]] for row in rows]]


def can_suggest():
    return NEURAL.exists() and (ROOT / "bar.json").exists() and all((root / f"fold{SPLITS - 1}").exists() for root in (READER, CLASSIFIER))


def new(rows, pages):
    """Suggestions for the unread lines of new workbooks. Both models run in the neural environment, one after the other."""
    unread = [row for row in rows if row["label"] is None and row["caption"]]
    if not unread:
        return []
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder)
        sheets = {row["id"].rpartition(":")[0] for row in unread}
        write_rows(place / "rows.jsonl", unread)
        write_rows(place / "pages.jsonl", [page for page in pages if page["id"] in sheets])
        for command in (
            ("reader", "--score", place / "pages.jsonl", place / "reader.npz", "--root", READER),
            ("classifier", "--score", place / "rows.jsonl", "--out", place / "classifier.npz", "--tag", CLASSIFIER.name, "--all-folds"),
        ):
            subprocess.run([str(NEURAL), "-B", "run.py", *map(str, command)], check=True, capture_output=True)
        answers = unanimous(Joint.load(), unread, stacked(place / "reader.npz", unread), stacked(place / "classifier.npz", unread))
    return [suggestion(row, answer) for row, answer in zip(unread, answers, strict=True) if answer]
