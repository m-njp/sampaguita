import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from sampaguita.core.policy import load_policy
from sampaguita.model import mondrianConformal
from sampaguita.model.classNames import LABELS, NONE

ROOT = Path("artifacts/model/jointReading")
RISK = load_policy().risk["jointPhraseRisk"]
CONFIDENCE = load_policy().risk["phraseConfidence"]
NOTHING = LABELS.index(NONE)


def choice(logits, mask):
    values = np.where(mask, np.asarray(logits, dtype=float), -np.inf)
    ordered = np.sort(values, axis=1)
    second = np.where(np.isfinite(ordered[:, -2]), ordered[:, -2], ordered[:, -1])
    return values.argmax(1), ordered[:, -1] - second


def both(rows, scores):
    mask = mondrianConformal.allowed_mask(rows)
    tops, leads = zip(*(choice(logits, mask) for logits in scores), strict=True)
    return np.where(tops[0] == tops[1], tops[0], NOTHING), leads


def lowest_bar(phrases, tops, wanted, sure):
    best = defaultdict(lambda: [-1.0, -1.0])
    for phrase, top, want, value in zip(phrases, tops, wanted, sure, strict=True):
        if top != NOTHING:
            place = best[phrase]
            place[int(top != want)] = max(place[int(top != want)], float(value))
    pairs, found = np.array(list(best.values()) or [[-1.0, -1.0]]), np.inf
    for candidate in sorted(set(pairs[pairs > 0]), reverse=True):
        accepted, wrong = int((pairs.max(1) >= candidate).sum()), int((pairs[:, 1] >= candidate).sum())
        if mondrianConformal.upper(wrong, accepted, CONFIDENCE) <= RISK:
            found = float(candidate)
    return found


class Joint:
    def __init__(self, usual, bar):
        self.usual, self.bar = list(usual), bar

    @classmethod
    def fit(cls, rows, scores):
        tops, leads = both(rows, scores)
        joint = cls([float(np.median(lead[tops != NOTHING])) for lead in leads], np.inf)
        joint.bar = lowest_bar([row["phrase"] for row in rows], tops, [LABELS.index(row["label"]) for row in rows], joint.sure(leads))
        return joint

    def sure(self, leads):
        return np.minimum(*(lead / usual for lead, usual in zip(leads, self.usual, strict=True)))

    def answers(self, rows, scores):
        tops, leads = both(rows, scores)
        return [LABELS[top] if top != NOTHING and value >= self.bar else None for top, value in zip(tops, self.sure(leads), strict=True)]

    def save(self, root=ROOT, **details):
        root.mkdir(parents=True, exist_ok=True)
        (root / "bar.json").write_text(json.dumps(dict(usual=self.usual, bar=self.bar, risk=RISK, **details), indent=1) + "\n", encoding="utf8", newline="\n")

    @classmethod
    def load(cls, root=ROOT):
        saved = json.loads((root / "bar.json").read_text(encoding="utf8"))
        return cls(saved["usual"], saved["bar"])
