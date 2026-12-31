"""Rank town-years by how unusual their account ratios are. A reading order, never a finding."""

from itertools import combinations

import numpy as np
from sklearn.ensemble import IsolationForest

from sampaguita.discovery.ratioSchema import SCHEMA

METHODS = ("pca", "forest", "mad")
VERSIONS = {"+".join(sub): sub for methodCount in (1, 2, 3) for sub in combinations(METHODS, methodCount)}
FULL = "+".join(METHODS)
ZERO = 1e-7


def usable(row):
    return len({field["account"] for field, present in zip(SCHEMA, row["mask"], strict=True) if present}) >= 3


def partitions(data):
    groups = {lgu: position % 5 for position, lgu in enumerate(sorted({row["lgu"] for row in data}))}
    for fold in range(5):
        blocked = set()
        parts = {}
        for name, group in [
            ("test", {fold}),
            ("cal", {(fold + 1) % 5}),
            ("fit", set(range(5)) - {fold, (fold + 1) % 5}),
        ]:
            rows = [
                row
                for row in data
                if groups[row["lgu"]] in group and usable(row) and row["template"] not in blocked
            ]
            if not rows:
                raise ValueError("Empty partition")
            parts[name] = rows
            blocked.update(row["template"] for row in rows)
        yield fold, parts


def matrix(rows):
    return np.array([row["values"] for row in rows], dtype=float)


def signed(values):
    return np.sign(values) * np.log1p(abs(values))


def transform(values, stats):
    mask = np.isfinite(values) & stats["support"]
    centered = signed(np.clip(values, stats["lo"], stats["hi"])) - stats["median"]
    scaled = np.where(mask, centered / stats["iqr"], 0.0)
    zScores = np.where(mask, 0.67448975 * (signed(values) - stats["median"]) / stats["mad"], 0.0)
    return scaled, mask, zScores


def robust_basis(values, mask, rank=6):
    low = np.zeros_like(values)
    for _ in range(30):
        update = low + np.where(mask, np.clip(values - low, -1.345, 1.345), 0.0)
        _, _, rightSingularVectors = np.linalg.svd(update, full_matrices=False)
        basis = rightSingularVectors[:rank]
        low = update @ basis.T @ basis
    return basis


def fit(values, seed):
    support = np.isfinite(values).sum(0) >= 3
    safe = np.where(support, values, 0.0)
    lowerClip, upperClip = np.nanquantile(safe, [0.005, 0.995], axis=0)
    logged = signed(np.clip(safe, lowerClip, upperClip))
    lowerQuartile, median, upperQuartile = np.nanquantile(logged, [0.25, 0.5, 0.75], axis=0)
    stats = dict(
        lo=lowerClip,
        hi=upperClip,
        median=median,
        iqr=np.maximum(upperQuartile - lowerQuartile, ZERO),
        mad=np.maximum(np.nanmedian(abs(logged - median), axis=0), ZERO),
        support=support,
        expected=np.nanmedian(safe, axis=0),
    )
    scaled, mask, _ = transform(values, stats)
    basis = robust_basis(scaled, mask)
    forest = IsolationForest(n_estimators=256, random_state=seed, n_jobs=1).fit(scaled)
    return stats, basis, forest


def score(model, values, explain=False):
    stats, basis, forest = model
    scaled, mask, zScores = transform(values, stats)
    fitted = scaled @ basis.T @ basis
    errors = np.where(mask, abs(scaled - fitted), 0.0)
    isolation = -forest.score_samples(scaled)
    parts = {"pca": np.log1p(errors.max(1)), "forest": isolation, "mad": np.log1p(abs(zScores).max(1))}
    scores = {name: np.mean([parts[method] for method in methods], axis=0) for name, methods in VERSIONS.items()}
    if not explain:
        return scores, []
    rowPositions, columnPositions = np.where(mask)
    perturbed = scaled[rowPositions].copy()
    perturbed[np.arange(len(rowPositions)), columnPositions] = 0
    drop = np.zeros_like(values)
    drop[rowPositions, columnPositions] = isolation[rowPositions] + forest.score_samples(perturbed)
    strength = np.log1p(abs(zScores)) + np.log1p(errors) + np.maximum(drop, 0)
    explanations = []
    for rowPosition, observed in enumerate(mask):
        explanations.append(
            attribute(values[rowPosition], observed, stats["expected"], zScores[rowPosition], errors[rowPosition], drop[rowPosition], strength[rowPosition])
        )
    return scores, explanations


def attribute(values, observed, expected, zScores, errors, drop, strength):
    peaks = {}
    for column in np.flatnonzero(observed).tolist():
        operands = {
            key.removeprefix("prior_").removeprefix("original_") for key in SCHEMA[column]["operands"]
        }
        for account in operands:
            peaks.setdefault(account, []).append((float(strength[column]), column))

    def order(account):
        return (
            [-strength for strength in sorted([strength for strength, _ in peaks[account]], reverse=True)]
            + [0.0] * (len(SCHEMA) - len(peaks[account])),
            account,
        )

    ordered = sorted(peaks, key=order)
    if len(ordered) < 3:
        raise ValueError("Insufficient supported accounts")
    output = []
    for account in ordered[:3]:
        contribution, column = max(peaks[account])
        schema = SCHEMA[column]
        output.append(
            dict(
                account=account,
                feature=column,
                formula=schema["formula"],
                actual=float(values[column]),
                expected=float(expected[column]),
                signed_z=float(zScores[column]),
                pca_residual=float(errors[column]),
                forest_drop=float(drop[column]),
                operands=schema["operands"],
                contribution=contribution,
                evidence_scores={str(account): strength for strength, account in peaks[account]},
            )
        )
    return output


def conformal(reference, queries):
    referenceScores = np.asarray(reference)
    if not len(referenceScores) or not np.isfinite(referenceScores).all():
        raise ValueError("Invalid calibration scores")
    return (1 + (referenceScores[:, None] >= np.asarray(queries)).sum(axis=0)) / (len(referenceScores) + 1)


def benjamini_hochberg(pValues):
    pValues = np.asarray(pValues, dtype=float)
    if not np.isfinite(pValues).all() or ((pValues < 0) | (pValues > 1)).any():
        raise ValueError("Invalid p-values")
    order = np.argsort(pValues, kind="stable")
    values = pValues[order] * len(pValues) / np.arange(1, len(pValues) + 1)
    qValues = np.empty_like(pValues)
    qValues[order] = np.minimum.accumulate(values[::-1])[::-1].clip(0, 1)
    return qValues
