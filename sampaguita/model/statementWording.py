"""The same statement in other words, and what the owner's answers change about the words a reader learns from.

Free of torch, so the core environment can test it.
"""

import json
import random
import re
from pathlib import Path

from sampaguita.model.classNames import LABELS, NONE

WORDING = Path("reference/wordingBank.json")
FEEDBACK = Path("reference/humanFeedback.jsonl")
SPLITS = 5


def norm(text):
    return re.sub(r"[^a-z0-9ñ]+", " ", text.lower()).strip()


def owner_answers():
    """What the owner said a line means, saved by run.py feedback."""
    if not FEEDBACK.exists():
        return []
    answers = [json.loads(text) for text in FEEDBACK.read_text(encoding="utf8").splitlines()]
    return [answer for answer in answers if answer["kind"] == "meaning" and answer["answer"] in LABELS]


class Wording:
    """The wording bank split by fold: a fold never trains on the phrases used to calibrate and test it."""

    def __init__(self, fold, heldOut):
        bank = json.loads(WORDING.read_text(encoding="utf8"))
        self.rejected = {}

        def part(phrases):
            return [phrase for position, phrase in enumerate(phrases) if (position % SPLITS == fold) == heldOut]

        self.accounts = {label: part(phrases) for label, phrases in bank["accounts"].items()}
        self.others = {role: part(phrases) for role, phrases in bank["other_lines"].items()}
        self.headings = bank["headings"]
        for answer in owner_answers():
            self.learn(answer, heldOut)

    def learn(self, answer, heldOut):
        """The owner's reading of a phrase replaces the bank's; the reader's rejected guess becomes a preference."""
        phrase = norm(answer["caption"])
        for phrases in (*self.accounts.values(), *self.others.values()):
            phrases[:] = [other for other in phrases if norm(other) != phrase]
        if heldOut:
            return
        place = self.others[answer["role"]] if answer["answer"] == NONE else self.accounts[answer["answer"]]
        place.append(answer["caption"])
        if answer["guess"] != answer["answer"]:
            self.rejected[phrase] = answer["guess"]


def heading_key(line):
    words = norm(line["caption"]).split()
    if "current" in words:
        return "noncurrent" if "non" in words or "noncurrent" in words else "current"
    return line["section"] if len(words) <= 5 else None


def reworded(page, wording, chooser, rate, otherRate):
    """The same page with other wording for its accounts, headings and unrelated lines; labels stay as they are."""
    lines = []
    for line in page["lines"]:
        line = dict(line, phrase=None)
        label = line["label"]
        choices = ()
        if not line["amount"]:
            choices = wording.headings.get(heading_key(line), ()) if chooser.random() < rate else ()
        elif label in wording.accounts:
            choices = wording.accounts[label] if chooser.random() < rate else ()
        elif label == NONE and chooser.random() < otherRate:
            choices = wording.others[page["role"]]
        if choices:
            line["caption"] = line["phrase"] = chooser.choice(choices)
            line["rejected"] = wording.rejected.get(norm(line["phrase"]))
            style = chooser.random()
            if style < 0.2:
                line["caption"] = line["caption"].upper()
        lines.append(line)
    return dict(page, lines=lines)


def varied(page, wording, chooser):
    """A training view of a page: sometimes as printed, sometimes partly or fully reworded, sometimes with typing slips."""
    from sampaguita.model.semanticAugmentation import corrupt

    draw = chooser.random()
    if draw < 0.3:
        out = page
    else:
        rate = 1.0 if draw > 0.8 else chooser.uniform(0.2, 0.8)
        out = reworded(page, wording, chooser, rate, chooser.uniform(0.0, 0.6))
    keep = [
        line for line in out["lines"] if line["label"] not in (NONE, None) or not line["amount"] or chooser.random() > 0.1
    ]
    return dict(out, lines=[dict(line, caption=corrupt(line["caption"], chooser, rate=0.06)) for line in keep])


def with_feedback(pages):
    """Pages carrying the owner's answers about printed lines: the answer is the label, a rejected guess a preference."""
    answers = {answer["row"]: answer for answer in owner_answers() if answer["printed"]}
    if not answers:
        return pages
    out = []
    for page in pages:
        lines = []
        for line in page["lines"]:
            answer = answers.get(line["id"])
            if answer:
                line = dict(line, label=answer["answer"], rejected=answer["guess"] if answer["guess"] != answer["answer"] else None)
            lines.append(line)
        out.append(dict(page, lines=lines))
    return out


def reworded_views(pages, fold, count=4):
    """Held-out pages in held-out wording, used to calibrate how sure the reader may be about new phrases."""
    wording, chooser = Wording(fold, heldOut=True), random.Random(1000 + fold)
    return [reworded(page, wording, chooser, (0.5, 1.0)[view % 2], 0.5) for view in range(count) for page in pages]
