"""When the statement reader may be believed.

Three conditions, all fitted on towns and phrases the reader never saw. The conformal set holds one account only. The
page is not unusual for the reader (energy). And the reader is surer than a bar set per phrase, not per row: a caption
printed in 300 workbooks counts once, because a new statement brings new captions, not more copies of old ones.
"""

from collections import defaultdict
from pathlib import Path

import numpy as np

from sampaguita.model import mondrianConformal
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.pageFiles import read_pages
from sampaguita.model.statementWording import SPLITS, norm

ROOT = Path("artifacts/model/statementReader")
PHRASE_RISK = 0.01
VOTES = 3


def calibration_rows(folds=range(SPLITS), root=ROOT):
    """Held-out lines as printed and in held-out wording, with their scores."""
    lines = {line["id"]: (page, line) for page in read_pages() for line in page["lines"] if line["amount"]}
    rows, logits = [], []
    for fold in folds:
        for name in ("oof", "reworded"):
            scores = np.load(root / f"{name}{fold}.npz")
            labels = scores["labels"] if "labels" in scores else [lines[str(row)][1]["label"] for row in scores["ids"]]
            for row, values, phrase, label in zip(scores["ids"], scores["logits"], scores["phrases"], labels, strict=True):
                page, line = lines[str(row)]
                line = dict(line, label=str(label) if label else None)
                if line["label"] and line["allowed"] and line["label"] in line["allowed"]:
                    rows.append(
                        dict(
                            id=str(row),
                            phrase=norm(str(phrase) or line["caption"]),
                            printed=name == "oof",
                            label=line["label"],
                            allowed=line["allowed"],
                            group=page["group"],
                            fold=fold,
                        )
                    )
                    logits.append(values)
    return rows, np.array(logits, dtype=float)


def phrase_bar(rows, probs, risk=PHRASE_RISK, confidence=0.9):
    """The lowest bar at which the share of phrases ever accepted wrongly stays under the risk, with the given confidence."""
    best = defaultdict(lambda: [0.0, 0.0])
    for row, values in zip(rows, probs, strict=True):
        top = LABELS[int(values.argmax())]
        if top != NONE:
            place = best[row["phrase"]]
            place[top != row["label"]] = max(place[top != row["label"]], float(values.max()))
    right = np.array([place[0] for place in best.values()])
    wrong = np.array([place[1] for place in best.values()])
    bar = 1.0
    for candidate in sorted(set(np.round(np.concatenate([right, wrong]), 6)), reverse=True):
        accepted = int(((right >= candidate) | (wrong >= candidate)).sum())
        if mondrianConformal.upper(int((wrong >= candidate).sum()), accepted, confidence) <= risk:
            bar = float(candidate)
    return bar


class Trust:
    """Everything fitted once on the calibration rows."""

    def fit(self, rows, logits):
        mask = mondrianConformal.allowed_mask(rows)
        folds = sorted({row["fold"] for row in rows})
        labels = [LABELS.index(row["label"]) for row in rows]
        self.temperature = mondrianConformal.fit_temperature(logits, labels, mask)
        probs = mondrianConformal.softmax(logits / self.temperature, mask)
        self.calibration = mondrianConformal.Calibration.fit(rows, probs)
        self.limits = {}
        energy = mondrianConformal.energy(logits, mask)
        for fold in folds:
            mine = energy[[position for position, row in enumerate(rows) if row["fold"] == fold]]
            self.limits[fold] = float(np.quantile(mine, mondrianConformal.OOD_QUANTILE, method="higher"))
        self.bar = phrase_bar(rows, probs)
        return self

    def decide(self, rows, logits, folds=None):
        """logits is one array per row, or one stack per fold for lines no fold has seen."""
        mask = mondrianConformal.allowed_mask(rows)
        stacked = logits.ndim == 3
        layers = logits if stacked else logits[None]
        probs = np.stack([mondrianConformal.softmax(layer / self.temperature, mask) for layer in layers])
        energy = np.stack([mondrianConformal.energy(layer, mask) for layer in layers])
        limits = np.array([[self.limits[fold]] for fold in range(len(layers))]) if stacked else np.array([[self.limits[fold] for fold in folds]])
        strange = (energy > limits).sum(0) >= (VOTES if stacked else 1)
        mean = probs.mean(0)
        out = mondrianConformal.sets(rows, mean, self.calibration, foldProbabilities=probs if stacked else None)
        for decision, unusual, values in zip(out, strange, mean, strict=True):
            decision["ood"] = bool(unusual)
            decision["sure"] = float(values.max()) >= self.bar
        return out


def accepted(decision):
    """The account the reader may fill, or None. Saying none of these is always allowed."""
    if decision["ood"] or decision["cls"] is None:
        return None
    return decision["cls"] if decision["cls"] == NONE or decision["sure"] else None


def learned(rows, trust, root=ROOT):
    """Decisions for the training panel's own rows, each by the fold that never saw its town, and the accounts safe to fill."""
    scores = {}
    for fold in range(SPLITS):
        arrays = np.load(root / f"oof{fold}.npz")
        scores.update(zip(map(str, arrays["ids"]), arrays["logits"], strict=True))
    known = [row for row in rows if row["id"] in scores]
    decisions = trust.decide(known, np.array([scores[row["id"]] for row in known], dtype=float), [row["fold"] for row in known])
    for decision in decisions:
        decision["cls"] = accepted(decision)
    labelled = [position for position, row in enumerate(known) if row["label"]]
    risk = mondrianConformal.risk([known[position] for position in labelled], [decisions[position] for position in labelled])
    return {row["id"]: decision for row, decision in zip(known, decisions, strict=True)}, risk
