"""Frozen 2.5P decisions for rows no fold model has seen (the fresh blind panel)."""

import json
from pathlib import Path

import numpy as np

from sampaguita.model import mondrianConformal
from sampaguita.model.classNames import LABELS
from sampaguita.model.trainingRows import read

LEARNED = Path("results/dashboard/development/learned_v25p.json")
VOTES = 3


def _default_root():
    from sampaguita.model.developmentRun import MODEL

    for tag in ("multitaskRecipe", "robustRecipe"):
        if (MODEL / tag / "oof0.npz").exists():
            return MODEL / tag
    return MODEL


def calibration(root=None, outOfDistributionMode="energy_lexical", temp=True):
    from sampaguita.model.developmentRun import load_vocabs, qwen_arrays

    root = Path(root) if root else _default_root()
    rowsPath = root / "rows.jsonl" if (root / "rows.jsonl").exists() else None
    pool = read(rowsPath) if rowsPath else read()
    mask = mondrianConformal.allowed_mask(pool)
    logits, maha, _, valid = qwen_arrays(pool, root)
    vocabs = load_vocabs(root)
    temps = mondrianConformal.fold_temperatures(pool, logits, mask) if temp else {fold: 1.0 for fold in range(5)}
    probs = mondrianConformal.scaled_softmax(logits, mask, temps, [row["fold"] for row in pool])
    rowIndices = [position for position, row in enumerate(pool) if valid[position] and row["label"]]
    calibration = mondrianConformal.Calibration.fit([pool[rowIndex] for rowIndex in rowIndices], probs[rowIndices])
    outOfDistributionArray = mondrianConformal.energy(logits, mask) if outOfDistributionMode in ("energy", "energy_lexical") else maha
    thresholds = mondrianConformal.out_of_distribution_thresholds([row for row, isValid in zip(pool, valid, strict=True) if isValid], outOfDistributionArray[valid])
    return calibration, thresholds, temps, outOfDistributionMode, vocabs


def section_calibration(root=None, temp=True):
    from sampaguita.model.developmentRun import qwen_section_arrays

    root = Path(root) if root else _default_root()
    rowsPath = root / "rows.jsonl" if (root / "rows.jsonl").exists() else None
    pool = read(rowsPath) if rowsPath else read()
    sectionLogits, valid = qwen_section_arrays(pool, root, prefix="oof_sec")
    if sectionLogits is None or not valid.all():
        return None, None
    temps = mondrianConformal.section_fold_temperatures(pool, sectionLogits) if temp else {fold: 1.0 for fold in range(5)}
    mask = np.ones_like(sectionLogits, dtype=bool)
    probs = mondrianConformal.scaled_softmax(sectionLogits, mask, temps, [row["fold"] for row in pool])
    return mondrianConformal.SectionCalibration.fit(pool, probs), temps


def decide_sections(rows, scores, root=None, respectRole=False):
    foldArrays = np.load(scores) if isinstance(scores, (str, Path)) else scores
    if "sec_logits" not in foldArrays:
        return {}
    sectionCalibration, sectionTemps = section_calibration(root)
    if sectionCalibration is None:
        return {}
    sectionLogits = np.asarray(foldArrays["sec_logits"], dtype=float)
    mask = mondrianConformal.section_allowed_mask(rows, respectRole=respectRole)
    foldProbabilities = np.stack([mondrianConformal.softmax(sectionLogits[fold] / sectionTemps[fold], mask) for fold in range(5)])
    probs = foldProbabilities.mean(0)
    sets = mondrianConformal.section_sets(rows, probs, sectionCalibration, foldProbabilities=foldProbabilities, respectRole=respectRole)
    return {row["id"]: sectionSet for row, sectionSet in zip(rows, sets, strict=True)}


def decide(rows, scores, root=None, learned=LEARNED):
    foldArrays = np.load(scores) if isinstance(scores, (str, Path)) else scores
    assert [str(rowId) for rowId in foldArrays["ids"].tolist()] == [row["id"] for row in rows], "scores and rows differ"
    logits, maha = np.asarray(foldArrays["logits"], dtype=float), np.asarray(foldArrays["maha"], dtype=float)
    assert logits.shape == (5, len(rows), len(LABELS)) and maha.shape == (5, len(rows))
    info = calibration(root)
    if len(info) == 2:
        fittedCalibration, thresholds = info
        temps, outOfDistributionMode, vocabs = {fold: 1.0 for fold in range(5)}, "maha", {}
    else:
        fittedCalibration, thresholds, temps, outOfDistributionMode, vocabs = info
    mask = mondrianConformal.allowed_mask(rows)
    foldProbabilities = np.stack([mondrianConformal.softmax(logits[fold] / temps[fold], mask) for fold in range(5)])
    probs = foldProbabilities.mean(0)
    sets = mondrianConformal.sets(rows, probs, fittedCalibration, foldProbabilities=foldProbabilities)
    outOfDistributionValues = (
        np.stack([mondrianConformal.energy(logits[fold], mask) for fold in range(5)])
        if outOfDistributionMode in ("energy", "energy_lexical")
        else maha
    )
    limit = np.array([thresholds[fold] for fold in range(5)])[:, None]
    perFold = outOfDistributionValues > limit
    if outOfDistributionMode == "energy_lexical" and vocabs:
        lexicalFlags = np.array(
            [
                [mondrianConformal.lexical_novelty(row.get("prompt", ""), vocabs.get(fold)) >= mondrianConformal.LEXICAL_OOD for row in rows]
                for fold in range(5)
            ]
        )
        perFold = perFold | lexicalFlags
    flags = perFold.sum(0)
    out = {}
    for position, (row, predictionSet) in enumerate(zip(rows, sets, strict=True)):
        predictionSet["ood"] = bool(flags[position] >= VOTES)
        predictionSet["ood_votes"] = int(flags[position])
        predictionSet["maha"] = round(float(np.median(maha[:, position])), 4)
        if outOfDistributionMode in ("energy", "energy_lexical"):
            predictionSet["energy"] = round(float(np.median(outOfDistributionValues[:, position])), 4)
        out[row["id"]] = predictionSet
    eligible = tuple(json.loads(Path(learned).read_text(encoding="utf8"))["risk"]["eligible"])
    return out, eligible
