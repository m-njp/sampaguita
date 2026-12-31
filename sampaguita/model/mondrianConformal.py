"""Mondrian (class-conditional) conformal decisions, per-class risk control and OOD rejection."""

import math
import re
from dataclasses import dataclass

import numpy as np

from sampaguita.model.classNames import (
    LABELS,
    NONE,
    PERFORMANCE,
    PERFORMANCE_SECTIONS,
    POSITION,
    POSITION_SECTIONS,
    SECTIONS,
)

ALPHA = 0.01
CLASS_RISK = 0.025
ROLE_RISK = 0.01
CONFIDENCE = 0.95
MIN_ACCEPTED = 30
OOD_QUANTILE = 0.99
LEXICAL_OOD = 0.65
STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "into",
        "that",
        "this",
        "its",
        "are",
        "was",
        "were",
        "has",
        "have",
        "had",
        "not",
        "but",
        "all",
        "any",
        "per",
        "of",
        "in",
        "on",
        "at",
        "by",
        "as",
        "or",
        "an",
        "is",
        "be",
    }
)
INDEX = {label: position for position, label in enumerate(LABELS)}
SECTION_INDEX = {section: position for position, section in enumerate(SECTIONS)}
ROLE_CLASSES = {"position": POSITION, "performance": PERFORMANCE}
ROLE_SECTIONS = {
    "position": POSITION_SECTIONS + ("other",),
    "performance": PERFORMANCE_SECTIONS + ("other",),
}


def lexical_novelty(prompt, vocab):
    from sampaguita.model.semanticAugmentation import extract_row_caption, repair_caption

    if not vocab:
        return 0.0
    caption = repair_caption(extract_row_caption(prompt), vocab).lower()
    words = [word for word in re.findall(r"\b[a-z]{2,}\b", caption) if word not in STOPWORDS]
    if not words:
        return 1.0
    return sum(word not in vocab for word in words) / len(words)


def fit_temperature(logits, labels, mask, bounds=(0.25, 5.0)):
    from scipy.optimize import minimize_scalar

    maskedLogits = np.where(mask, logits.astype(np.float64), -np.inf)
    labelArray = np.asarray(labels, dtype=np.int64)
    if len(labelArray) == 0:
        return 1.0

    def negative_log_likelihood(temperature):
        scaled = maskedLogits / temperature
        scaled = scaled - scaled.max(axis=1, keepdims=True)
        logSumExp = np.log(np.exp(scaled).sum(axis=1))
        return float(-np.mean(scaled[np.arange(len(labelArray)), labelArray] - logSumExp))

    result = minimize_scalar(negative_log_likelihood, bounds=bounds, method="bounded")
    return round(float(result.x), 4)


def nll_score(probs, labels):
    labelArray = np.asarray(labels, dtype=np.int64)
    if len(labelArray) == 0:
        return 0.0
    trueProbabilities = np.clip(probs[np.arange(len(labelArray)), labelArray].astype(np.float64), 1e-15, 1.0)
    return float(-np.mean(np.log(trueProbabilities)))


def brier_score(probs, labels):
    labelArray = np.asarray(labels, dtype=np.int64)
    if len(labelArray) == 0:
        return 0.0
    probabilityArray = np.asarray(probs, dtype=np.float64)
    onehot = np.zeros_like(probabilityArray)
    onehot[np.arange(len(labelArray)), labelArray] = 1.0
    return float(np.mean(np.sum((probabilityArray - onehot) ** 2, axis=1)))


def expected_calibration_error(probs, labels, bins=15):
    labelArray = np.asarray(labels, dtype=np.int64)
    if len(labelArray) == 0:
        return 0.0
    probabilityArray = np.asarray(probs, dtype=np.float64)
    conf = probabilityArray.max(axis=1)
    pred = probabilityArray.argmax(axis=1)
    correct = (pred == labelArray).astype(np.float64)
    edges = np.linspace(0.0, 1.0, bins + 1)
    total = 0.0
    count = len(labelArray)
    for binIndex in range(bins):
        lowerEdge, upperEdge = edges[binIndex], edges[binIndex + 1]
        inBin = (conf >= lowerEdge) & (conf <= upperEdge) if binIndex == 0 else (conf > lowerEdge) & (conf <= upperEdge)
        binCount = int(inBin.sum())
        if binCount:
            total += (binCount / count) * abs(float(correct[inBin].mean()) - float(conf[inBin].mean()))
    return float(total)


def calibration_metrics(probs, labels, bins=15):
    return dict(
        n=len(labels),
        nll=round(nll_score(probs, labels), 6),
        brier=round(brier_score(probs, labels), 6),
        ece=round(expected_calibration_error(probs, labels, bins=bins), 6),
    )


def fold_temperatures(rows, logits, mask):
    out = {}
    for fold in sorted({row["fold"] for row in rows}):
        rowIndices = [position for position, row in enumerate(rows) if row["label"] and row["fold"] != fold]
        labelIndices = [INDEX[rows[rowIndex]["label"]] for rowIndex in rowIndices]
        out[fold] = fit_temperature(logits[rowIndices], labelIndices, mask[rowIndices])
    return out


def section_fold_temperatures(rows, sectionLogits, mask=None):
    allowedMask = mask if mask is not None else np.ones_like(sectionLogits, dtype=bool)
    out = {}
    for fold in sorted({row["fold"] for row in rows}):
        rowIndices = [position for position, row in enumerate(rows) if row.get("section") in SECTION_INDEX and row["fold"] != fold]
        sectionIndices = [SECTION_INDEX[rows[rowIndex]["section"]] for rowIndex in rowIndices]
        out[fold] = fit_temperature(sectionLogits[rowIndices], sectionIndices, allowedMask[rowIndices])
    return out


def scaled_softmax(logits, mask, temperatures, folds=None):
    scaledLogits = logits.astype(np.float64)
    if isinstance(temperatures, dict):
        foldTemperatures = np.array([temperatures[fold] for fold in folds], dtype=np.float64)[:, None]
        scaledLogits = scaledLogits / foldTemperatures
    else:
        scaledLogits = scaledLogits / float(temperatures)
    return softmax(scaledLogits, mask)


def upper(errors, trials, confidence=CONFIDENCE):
    from scipy.stats import beta

    if trials == 0 or errors >= trials:
        return 1.0
    return float(beta.ppf(confidence, errors + 1, trials - errors))


def lower_clopper_pearson(successes, trials, confidence=0.99):
    from scipy.stats import beta

    if trials == 0 or successes <= 0:
        return 0.0
    return float(beta.ppf(1.0 - confidence, successes, trials - successes + 1))


def binomial_pvalue(successes, trials, nullProbability=0.5):
    if trials <= 0 or successes <= 0:
        return 1.0
    if successes > trials:
        return 0.0
    return float(sum(math.comb(trials, successCount) * (nullProbability**successCount) * ((1.0 - nullProbability) ** (trials - successCount)) for successCount in range(successes, trials + 1)))


def rescue_sheet_role(sectionDecisions, dataRowCount, minRows=7, alpha=0.01, minCoverage=0.50):
    positionSet = set(POSITION_SECTIONS)
    performanceSet = set(PERFORMANCE_SECTIONS)
    positionCount = sum(1 for sectionDecision in sectionDecisions if not sectionDecision.get("ood") and sectionDecision.get("section") in positionSet)
    performanceCount = sum(1 for sectionDecision in sectionDecisions if not sectionDecision.get("ood") and sectionDecision.get("section") in performanceSet)
    financialCount = positionCount + performanceCount
    majorityCount = max(positionCount, performanceCount)
    coverage = financialCount / max(1, dataRowCount)
    pValue = binomial_pvalue(majorityCount, financialCount, 0.5) if financialCount else 1.0
    lowerBound = lower_clopper_pearson(majorityCount, financialCount, 1.0 - alpha) if financialCount else 0.0
    rescued = "other"
    if (
        financialCount >= minRows
        and min(positionCount, performanceCount) == 0
        and coverage >= minCoverage
        and pValue <= alpha
        and lowerBound > 0.5
    ):
        rescued = "position" if positionCount > 0 else "performance"
    return dict(
        role=rescued,
        n_pos=positionCount,
        n_perf=performanceCount,
        n_fin=financialCount,
        n_data=dataRowCount,
        coverage=round(coverage, 4),
        p_binom=round(pValue, 6),
        lower_cp=round(lowerBound, 6),
    )


def section_allowed_mask(rows, respectRole=False):
    if not respectRole:
        return np.ones((len(rows), len(SECTIONS)), dtype=bool)
    allowedMask = np.zeros((len(rows), len(SECTIONS)), dtype=bool)
    for position, row in enumerate(rows):
        allowed = ROLE_SECTIONS.get(row.get("role"), SECTIONS)
        allowedMask[position, [SECTION_INDEX[section] for section in allowed]] = True
    return allowedMask


@dataclass(eq=False)
class SectionCalibration:
    by_section: dict

    @classmethod
    def fit(cls, rows, probs):
        """Sorted nonconformity scores per section, with each row's group and fold."""
        bySection = {}
        for section in SECTIONS:
            rowIndices = [position for position, row in enumerate(rows) if row.get("section") == section]
            scores = np.array([1.0 - probs[rowIndex, SECTION_INDEX[section]] for rowIndex in rowIndices])
            groups = np.array([rows[rowIndex]["group"] for rowIndex in rowIndices])
            folds = np.array([rows[rowIndex]["fold"] for rowIndex in rowIndices])
            order = np.argsort(scores)
            bySection[section] = (scores[order], groups[order], folds[order])
        return cls(bySection)

    def pvalue(self, section, score, group):
        scores, groups, _ = self.by_section[section]
        keep = groups != group
        count = int(keep.sum())
        return (1 + int((scores[keep] >= score - 1e-12).sum())) / (1 + count)

    def cross_pvalue(self, section, foldScores):
        scores, _, folds = self.by_section[section]
        hits = sum(int((scores[folds == fold] >= foldScore - 1e-12).sum()) for fold, foldScore in enumerate(foldScores))
        return (1 + hits) / (1 + len(scores))


def section_sets(rows, probs, calibration, alpha=ALPHA, foldProbabilities=None, respectRole=False):
    out = []
    for position, row in enumerate(rows):
        allowed = ROLE_SECTIONS.get(row.get("role"), SECTIONS) if respectRole else SECTIONS
        members, pvals = [], {}
        for candidateSection in allowed:
            if foldProbabilities is None:
                pValue = calibration.pvalue(candidateSection, 1.0 - probs[position, SECTION_INDEX[candidateSection]], row["group"])
            else:
                pValue = calibration.cross_pvalue(candidateSection, [1.0 - foldProbabilities[position, SECTION_INDEX[candidateSection]] for foldProbabilities in foldProbabilities])
            pvals[candidateSection] = pValue
            if pValue > alpha:
                members.append(candidateSection)
        top = SECTIONS[int(np.argmax(probs[position]))]
        section = members[0] if len(members) == 1 and members[0] == top else None
        out.append(
            dict(
                set=members,
                section=section,
                top=top,
                p=round(float(probs[position].max()), 6),
                pvalue=round(pvals.get(top, 0.0), 6),
            )
        )
    return out


def allowed_mask(rows):
    allowed = np.zeros((len(rows), len(LABELS)), dtype=bool)
    for position, row in enumerate(rows):
        allowed[position, [INDEX[label] for label in row["allowed"]]] = True
    return allowed


def softmax(logits, mask):
    maskedLogits = np.where(mask, logits.astype(np.float64), -np.inf)
    maskedLogits -= maskedLogits.max(axis=1, keepdims=True)
    exponentials = np.exp(maskedLogits)
    return exponentials / exponentials.sum(axis=1, keepdims=True)


def energy(logits, mask):
    maskedLogits = np.where(mask, logits.astype(np.float64), -np.inf)
    rowMaximum = maskedLogits.max(axis=1)
    return -(rowMaximum + np.log(np.exp(maskedLogits - rowMaximum[:, None]).sum(axis=1)))


@dataclass(eq=False)
class Calibration:
    by_class: dict

    @classmethod
    def fit(cls, rows, probs):
        """Sorted nonconformity scores per class, with each row's group and fold."""
        byClass = {}
        for label in LABELS:
            rowIndices = [position for position, row in enumerate(rows) if row["label"] == label]
            scores = np.array([1 - probs[rowIndex, INDEX[label]] for rowIndex in rowIndices])
            groups = np.array([rows[rowIndex]["group"] for rowIndex in rowIndices])
            folds = np.array([rows[rowIndex]["fold"] for rowIndex in rowIndices])
            order = np.argsort(scores)
            byClass[label] = (scores[order], groups[order], folds[order])
        return cls(byClass)

    def count(self, label, group=None):
        scores, groups, _ = self.by_class[label]
        return len(scores) if group is None else int((groups != group).sum())

    def pvalue(self, label, score, group):
        scores, groups, _ = self.by_class[label]
        keep = groups != group
        count = int(keep.sum())
        return (1 + int((scores[keep] >= score - 1e-12).sum())) / (1 + count)

    def cross_pvalue(self, label, foldScores):
        scores, _, folds = self.by_class[label]
        hits = sum(int((scores[folds == fold] >= foldScore - 1e-12).sum()) for fold, foldScore in enumerate(foldScores))
        return (1 + hits) / (1 + len(scores))


def sets(rows, probs, calibration, alpha=ALPHA, foldProbabilities=None):
    out = []
    for position, row in enumerate(rows):
        members, pvals = [], {}
        for label in row["allowed"]:
            if foldProbabilities is None:
                pValue = calibration.pvalue(label, 1 - probs[position, INDEX[label]], row["group"])
            else:
                pValue = calibration.cross_pvalue(label, [1 - foldProbabilities[position, INDEX[label]] for foldProbabilities in foldProbabilities])
            pvals[label] = pValue
            if pValue > alpha:
                members.append(label)
        top = LABELS[int(np.argmax(probs[position]))]
        cls = members[0] if len(members) == 1 and members[0] == top else None
        out.append(
            dict(
                set=members,
                cls=cls,
                top=top,
                p=round(float(probs[position].max()), 6),
                pvalue=round(pvals.get(top, 0.0), 6),
            )
        )
    return out


def risk(rows, decisions, mask=None):
    mask = mask if mask is not None else [True] * len(rows)
    perClass = {}
    for label in LABELS:
        if label == NONE:
            continue
        acceptedTruths = [
            row["label"]
            for row, decision, allowed in zip(rows, decisions, mask, strict=True)
            if allowed and row["label"] and decision["cls"] == label
        ]
        wrong = sum(truth != label for truth in acceptedTruths)
        perClass[label] = dict(accepted=len(acceptedTruths), wrong=wrong, upper=round(upper(wrong, len(acceptedTruths)), 6))
    eligible = {label for label, classRisk in perClass.items() if classRisk["accepted"] >= MIN_ACCEPTED and classRisk["upper"] <= CLASS_RISK}
    roles = {}
    for role, classes in ROLE_CLASSES.items():
        mine = sorted(
            (label for label in classes if label in eligible), key=lambda label: perClass[label]["wrong"] / perClass[label]["accepted"]
        )
        while mine:
            acceptedTotal = sum(perClass[label]["accepted"] for label in mine)
            wrongTotal = sum(perClass[label]["wrong"] for label in mine)
            if upper(wrongTotal, acceptedTotal) <= ROLE_RISK:
                break
            eligible.discard(mine.pop())
        acceptedTotal = sum(perClass[label]["accepted"] for label in mine)
        wrongTotal = sum(perClass[label]["wrong"] for label in mine)
        roles[role] = dict(classes=mine, accepted=acceptedTotal, wrong=wrongTotal, upper=round(upper(wrongTotal, acceptedTotal), 6))
    return dict(per_class=perClass, roles=roles, eligible=sorted(eligible))


def out_of_distribution_thresholds(rows, score, quantile=OOD_QUANTILE):
    out = {}
    for fold in sorted({row["fold"] for row in rows}):
        foldScores = np.array([score[position] for position, row in enumerate(rows) if row["fold"] == fold and row["label"]])
        level = min(1.0, math.ceil((len(foldScores) + 1) * quantile) / len(foldScores))
        out[fold] = float(np.quantile(foldScores, level, method="higher"))
    return out


def scores(pred, truth, classes):
    classF1 = {}
    for label in classes:
        truePositives = sum(prediction == label and truth == label for prediction, truth in zip(pred, truth, strict=True))
        falsePositives = sum(prediction == label and truth != label for prediction, truth in zip(pred, truth, strict=True))
        falseNegatives = sum(prediction != label and truth == label for prediction, truth in zip(pred, truth, strict=True))
        if truePositives + falseNegatives:
            classF1[label] = 0.0 if truePositives == 0 else 2 * truePositives / (2 * truePositives + falsePositives + falseNegatives)
    answered = [(prediction, truth) for prediction, truth in zip(pred, truth, strict=True) if prediction is not None]
    return dict(
        macro_f1=round(float(np.mean(list(classF1.values()))), 6) if classF1 else 0.0,
        answered=len(answered),
        n=len(truth),
        wrong=sum(prediction != truth for prediction, truth in answered),
        accuracy_answered=round(sum(prediction == truth for prediction, truth in answered) / max(1, len(answered)), 6),
        per_class={label: round(score, 6) for label, score in sorted(classF1.items())},
    )
