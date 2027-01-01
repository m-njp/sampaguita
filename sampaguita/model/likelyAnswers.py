from pathlib import Path

import numpy as np

from sampaguita.model import mondrianConformal
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.freshDecisions import VOTES, calibration
from sampaguita.model.readerDecisions import phrase_bar
from sampaguita.model.wordingRows import FOLDER, read_rows


class Likely:
    def __init__(self, temperatures, limits, bar=1.0):
        self.temperatures, self.limits, self.bar = temperatures, limits, bar

    @classmethod
    def fit(cls, root):
        rows = read_rows(Path(root) / FOLDER / "rows.jsonl")
        _, limits, temperatures, _, _ = calibration(root)
        likely = cls(temperatures, limits)
        likely.bar = phrase_bar(rows, likely.probabilities(rows, np.load(Path(root) / FOLDER / "scores.npz")["logits"]))
        return likely

    def probabilities(self, rows, logits):
        logits, mask = np.asarray(logits, dtype=float), mondrianConformal.allowed_mask(rows)
        folds = range(len(logits))
        if rows[0].get("fold") is None:
            probs = np.stack([mondrianConformal.softmax(logits[fold] / self.temperatures[fold], mask) for fold in folds]).mean(0)
            strange = sum(mondrianConformal.energy(logits[fold], mask) > self.limits[fold] for fold in folds) >= VOTES
        else:
            own = logits[[row["fold"] for row in rows], np.arange(len(rows))]
            probs = mondrianConformal.softmax(own / np.array([[self.temperatures[row["fold"]]] for row in rows]), mask)
            strange = mondrianConformal.energy(own, mask) > np.array([self.limits[row["fold"]] for row in rows])
        probs[strange] = np.eye(len(LABELS))[LABELS.index(NONE)]
        return probs

    def answers(self, rows, logits):
        tops = [(LABELS[int(values.argmax())], float(values.max())) for values in self.probabilities(rows, logits)]
        return [(top if top != NONE and self.bar < 1 and sure >= self.bar else None, sure) for top, sure in tops]


def tally(rows, answers, field="expect"):
    out = {}
    for row, (answer, _) in zip(rows, answers, strict=True):
        isAccount = row[field] not in (None, NONE)
        count = out.setdefault("accounts" if isAccount else "other lines", dict(lines=0, right=0, wrong=0))
        count["lines"] += 1
        count["right"] += bool(answer) and answer == row[field]
        count["wrong"] += bool(answer) and answer != row[field]
    return out
