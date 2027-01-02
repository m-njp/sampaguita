import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from sampaguita.core.policy import load_policy, upper_bound
from sampaguita.model.summaryMentions import ROOT, load, read_rows, years_contradict

REVIEW = Path("private-records/summary-matching-review.json")
BARS = ROOT / "bars.json"
MOST_WRONG = load_policy().risk["mostWrongShare"]
MOST_WRONG_SEALED = load_policy().risk["mostWrongShareSealed"]


def decide(scores, nothing, groups):
    highest = max(float(scores.max()), nothing)
    chances = np.exp(scores - highest)
    whole = chances.sum() + math.exp(nothing - highest)
    together = np.bincount(groups, weights=chances) / whole
    group = int(together.argmax())
    if math.exp(nothing - highest) / whole >= together[group]:
        return None, 0.0
    members = [place for place, other in enumerate(groups) if other == group]
    return max(members, key=lambda place: scores[place]), float(together[group])


def judged(system, part):
    mentions, reports = load(part)
    removed = set(json.loads(REVIEW.read_text(encoding="utf8"))[part])
    answers = {row["id"]: row for row in read_rows(ROOT / "scores" / f"{system}-{part}.jsonl")}
    out = []
    for mention in mentions:
        cells = reports[mention["town"], mention["reportYear"]]["cells"]
        doubted = mention["basis"] != "gap" and mention["id"] in removed
        if mention["label"] is None or doubted or years_contradict(mention, cells):
            continue
        answer = answers[mention["id"]]
        right = answer["cell"] in mention["label"]
        out.append(
            dict(
                id=mention["id"],
                town=mention["town"],
                row=mention["row"].lower(),
                basis=mention["basis"],
                known=bool(mention["label"]),
                cell=answer["cell"],
                sure=answer["sure"],
                right=right,
            )
        )
    return out


def measure(rows, bar):
    accepted = [row for row in rows if row["cell"] is not None and row["sure"] >= bar]
    right = sum(row["right"] for row in accepted)
    known = sum(row["known"] for row in rows)
    wordings = defaultdict(list)
    for row in rows:
        if row["known"]:
            wordings[row["row"]].append(row["right"] and row["cell"] is not None and row["sure"] >= bar)
    wrong = len(accepted) - right
    return dict(
        known=known,
        found=right,
        found_share=round(right / max(1, known), 4),
        first_choice=sum(row["right"] for row in rows),
        gaps=sum(row["basis"] == "gap" for row in rows),
        gaps_found=sum(row["basis"] == "gap" and row["right"] for row in accepted),
        accepted=len(accepted),
        wrong=wrong,
        wrong_share=round(wrong / max(1, len(accepted)), 4),
        wrong_upper=round(upper_bound(wrong, len(accepted)), 4),
        wordings=len(wordings),
        wordings_found=round(sum(sum(hits) / len(hits) for hits in wordings.values()) / max(1, len(wordings)), 4),
    )


def lowest_bar(rows, limit=MOST_WRONG):
    ranked = sorted((row for row in rows if row["cell"] is not None), key=lambda row: -row["sure"])
    bar, wrong = float("inf"), 0
    for place, row in enumerate(ranked):
        wrong += not row["right"]
        last = place + 1 == len(ranked) or ranked[place + 1]["sure"] < row["sure"]
        if last and wrong <= limit * (place + 1):
            bar = row["sure"]
    return bar


def set_bar(system):
    rows = judged(system, "setting")
    bar = lowest_bar(rows)
    bars = json.loads(BARS.read_text(encoding="utf8")) if BARS.exists() else {}
    bars[system] = bar
    BARS.write_text(json.dumps(bars, indent=1), encoding="utf8")
    result = measure(rows, bar)
    print(f"{system}: bar {bar:.4f}, {json.dumps(result)}")
    return result


def mistakes(system, part, bar):
    counts = Counter()
    for row in judged(system, part):
        if row["cell"] is not None and row["sure"] >= bar and not row["right"]:
            counts[row["row"]] += 1
    return counts
