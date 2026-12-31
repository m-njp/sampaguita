"""Learning and robustness gates G4 to G7 from out-of-fold scores (core environment)."""

import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from sampaguita.model import mondrianConformal
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.trainingRows import read
from sampaguita.structure.workbookPanels import load

OUT = Path("results/dashboard/development")
MODEL = Path("artifacts/model")
CHALLENGES = MODEL / "challenges"


def calibration(rows, probs, valid):
    rowIndices = [position for position, row in enumerate(rows) if valid[position] and row["label"]]
    return mondrianConformal.Calibration.fit([rows[rowIndex] for rowIndex in rowIndices], probs[rowIndices])


def decide(
    rows,
    logits,
    maha,
    calibration,
    thresholds,
    temps=None,
    outOfDistributionMode="energy_lexical",
    alpha=mondrianConformal.ALPHA,
    vocabs=None,
):
    mask = mondrianConformal.allowed_mask(rows)
    if temps is not None:
        probs = mondrianConformal.scaled_softmax(logits, mask, temps, [row["fold"] for row in rows])
    else:
        probs = mondrianConformal.softmax(logits, mask)
    out = mondrianConformal.sets(rows, probs, calibration, alpha=alpha)
    energies = mondrianConformal.energy(logits, mask)
    vocabs = vocabs or {}
    for decision, row, mahalanobisValue, energyValue in zip(out, rows, maha, energies, strict=True):
        score = energyValue if outOfDistributionMode in ("energy", "energy_lexical") else mahalanobisValue
        lexical = (
            mondrianConformal.lexical_novelty(row["prompt"], vocabs.get(row["fold"]))
            if outOfDistributionMode == "energy_lexical"
            else 0.0
        )
        decision["ood"] = bool(
            score > thresholds[row["fold"]] or (outOfDistributionMode == "energy_lexical" and lexical >= mondrianConformal.LEXICAL_OOD)
        )
        decision["maha"], decision["energy"], decision["lexical_novelty"] = float(mahalanobisValue), float(energyValue), float(lexical)
        decision["answer"] = None if decision["ood"] else decision["cls"]
    return out


def challenge(name, challengeFolder=CHALLENGES, allFolds=False, jsonlFolder=None):
    jpath = (Path(jsonlFolder) if jsonlFolder else Path(challengeFolder)) / f"{name}.jsonl"
    if not jpath.exists():
        jpath = CHALLENGES / f"{name}.jsonl"
    rows = [json.loads(line) for line in open(jpath, encoding="utf8")]
    challengeArrays = np.load(Path(challengeFolder) / f"{name}.npz")
    assert challengeArrays["ids"].tolist() == [row["id"] for row in rows]
    if allFolds:
        sectionLogits = challengeArrays["sec_logits"] if "sec_logits" in challengeArrays.files else None
        baseCosine = challengeArrays["base_cos"] if "base_cos" in challengeArrays.files else None
        return rows, challengeArrays["logits"], challengeArrays["maha"], baseCosine, sectionLogits
    folds = np.array([row["fold"] for row in rows])
    logits = challengeArrays["logits"][folds, np.arange(len(rows))]
    maha = challengeArrays["maha"][folds, np.arange(len(rows))]
    baseCosine = challengeArrays["base_cos"][folds, np.arange(len(rows))] if "base_cos" in challengeArrays.files else None
    return rows, logits, maha, baseCosine


def auroc(negativeScores, positiveScores):
    negativeScores, positiveScores = np.asarray(negativeScores), np.asarray(positiveScores)
    allv = np.concatenate([negativeScores, positiveScores])
    ranks = allv.argsort().argsort() + 1.0
    _, inverse, counts = np.unique(allv, return_inverse=True, return_counts=True)
    sums = np.bincount(inverse, weights=ranks)
    ranks = (sums / counts)[inverse]
    positiveRankSum = ranks[len(negativeScores) :].sum()
    return float((positiveRankSum - len(positiveScores) * (len(positiveScores) + 1) / 2) / (len(positiveScores) * len(negativeScores)))


def perturbations(rows, decisions):
    perVariant = defaultdict(Counter)
    clean = {row["case"]: decision["answer"] for row, decision in zip(rows, decisions, strict=True) if row["variant"] == "clean"}
    for row, decision in zip(rows, decisions, strict=True):
        variant, answer = row["variant"], decision["answer"]
        perVariant[variant]["answered" if answer else "abstained"] += 1
        if answer:
            perVariant[variant]["correct" if answer == row["expect"] else "wrong"] += 1
        if variant != "clean" and clean.get(row["case"]) is not None:
            perVariant[variant]["same as clean" if answer == clean[row["case"]] else "changed from clean"] += 1
    return {variant: dict(sorted(variantCounts.items())) for variant, variantCounts in sorted(perVariant.items())}


def zero_overlap(rows, decisions):
    seen = defaultdict(set)
    for row in rows:
        if row["label"]:
            for fold in range(5):
                if row["fold"] != fold:
                    seen[fold].add(row["key"])
    rowIndices = [position for position, row in enumerate(rows) if row["label"] and row["key"] not in seen[row["fold"]]]
    classes = [label for label in LABELS if label != NONE]
    truth = [rows[rowIndex]["label"] for rowIndex in rowIndices]
    out = dict(rows=len(rowIndices))
    for name, armDecisions in decisions.items():
        pred = [None if armDecisions[rows[rowIndex]["id"]]["ood"] else armDecisions[rows[rowIndex]["id"]]["cls"] for rowIndex in rowIndices]
        out[name] = mondrianConformal.scores(pred, truth, classes)
    return out


def _evaluate_split_arm(
    root, challengeName, challengeFolder, outOfDistributionMode="energy_lexical", alpha=mondrianConformal.ALPHA, useTemp=True, jsonlFolder=None
):
    from sampaguita.model.developmentRun import load_vocabs, qwen_arrays

    rowsPath = root / "rows.jsonl" if (root / "rows.jsonl").exists() else MODEL / "rows.jsonl"
    pool = read(rowsPath)
    mask = mondrianConformal.allowed_mask(pool)
    qlogits, maha, _, valid = qwen_arrays(pool, root)
    vocabs = load_vocabs(root)
    temps = mondrianConformal.fold_temperatures(pool, qlogits, mask) if useTemp else None
    probs = (
        mondrianConformal.scaled_softmax(qlogits, mask, temps, [row["fold"] for row in pool])
        if temps
        else mondrianConformal.softmax(qlogits, mask)
    )
    fittedCalibration = calibration(pool, probs, valid)
    outOfDistributionScores = mondrianConformal.energy(qlogits, mask) if outOfDistributionMode in ("energy", "energy_lexical") else maha
    thresholds = mondrianConformal.out_of_distribution_thresholds([row for row, isValid in zip(pool, valid, strict=True) if isValid], outOfDistributionScores[valid])
    srow, slog, smaha, _ = challenge(challengeName, challengeFolder, jsonlFolder=jsonlFolder)
    sdec = decide(srow, slog, smaha, fittedCalibration, thresholds, temps, outOfDistributionMode, alpha, vocabs)
    perVariant = defaultdict(Counter)
    okById = {}
    for row, decision in zip(srow, sdec, strict=True):
        variant, answer = row["variant"], decision["answer"]
        perVariant[variant]["total"] += 1
        perVariant[variant]["answered" if answer else "abstained"] += 1
        if answer:
            perVariant[variant]["correct" if answer == row["expect"] else "wrong"] += 1
        okById[row["id"]] = bool(answer == row["expect"])
    totals = Counter()
    for variantCounts in perVariant.values():
        totals.update(variantCounts)
    return dict(
        by_variant={variant: dict(sorted(variantCounts.items())) for variant, variantCounts in sorted(perVariant.items())},
        totals=dict(sorted(totals.items())),
    ), okById


def _evaluate_title_rescue(rows, root, challengeFolder, thresholds, temps, outOfDistributionMode, alpha, vocabs):
    from sampaguita.model.developmentRun import qwen_section_arrays

    titleRescuePath = Path(challengeFolder) / "title_rescue.npz"
    if not titleRescuePath.exists():
        return None
    sectionOutOfFold, sectionValid = qwen_section_arrays(rows, root, prefix="oof_sec")
    if sectionOutOfFold is None or not sectionValid.all():
        return None
    sectionTemps = mondrianConformal.section_fold_temperatures(rows, sectionOutOfFold)
    sectionMaskAll = np.ones_like(sectionOutOfFold, dtype=bool)
    sectionOutOfFoldProbabilities = mondrianConformal.scaled_softmax(sectionOutOfFold, sectionMaskAll, sectionTemps, [row["fold"] for row in rows])
    sectionCalibration = mondrianConformal.SectionCalibration.fit(rows, sectionOutOfFoldProbabilities)
    trows, tlog, tmaha, _, tsec = challenge("title_rescue", challengeFolder, allFolds=True)
    if tsec is None:
        return None
    bySheet = defaultdict(list)
    for position, titleRow in enumerate(trows):
        bySheet[titleRow["sheet_id"]].append((position, titleRow))
    sheetResults = []
    developmentTotal = developmentOk = developmentWrong = developmentAbstain = 0
    outOfDistributionTotal = outOfDistributionRejected = outOfDistributionFalse = 0
    for sheetId, items in sorted(bySheet.items()):
        idxs = [position for position, _ in items]
        srows = [sheetRow for _, sheetRow in items]
        source = srows[0]["source"]
        expectRole = srows[0]["expect_role"]
        dataRowCount = srows[0]["n_data"]
        smask = mondrianConformal.allowed_mask(srows)
        if source == "development":
            fold = srows[0]["fold"]
            foldLogits = tlog[fold, idxs]
            foldSectionLogits = tsec[fold, idxs]
            foldMahalanobis = tmaha[fold, idxs]
            sectionProbabilities = mondrianConformal.softmax(foldSectionLogits / sectionTemps[fold], np.ones_like(foldSectionLogits, dtype=bool))
            sectionSets = mondrianConformal.section_sets(srows, sectionProbabilities, sectionCalibration, alpha=alpha, respectRole=False)
            foldEnergy = mondrianConformal.energy(foldLogits, smask)
            for sectionSet, titleRow, energyValue, mahalanobisValue in zip(sectionSets, srows, foldEnergy, foldMahalanobis, strict=True):
                oodScore = energyValue if outOfDistributionMode in ("energy", "energy_lexical") else mahalanobisValue
                lexical = (
                    mondrianConformal.lexical_novelty(titleRow["prompt"], vocabs.get(fold))
                    if outOfDistributionMode == "energy_lexical"
                    else 0.0
                )
                sectionSet["ood"] = bool(
                    oodScore > thresholds[fold] or (outOfDistributionMode == "energy_lexical" and lexical >= mondrianConformal.LEXICAL_OOD)
                )
        else:
            foldSectionProbabilities = np.stack(
                [
                    mondrianConformal.softmax(
                        tsec[fold, idxs] / sectionTemps[fold], np.ones((len(idxs), tsec.shape[2]), dtype=bool)
                    )
                    for fold in range(5)
                ]
            )
            sectionSets = mondrianConformal.section_sets(
                srows, foldSectionProbabilities.mean(0), sectionCalibration, alpha=alpha, foldProbabilities=foldSectionProbabilities, respectRole=False
            )
            oodMatrix = np.stack(
                [
                    mondrianConformal.energy(tlog[fold, idxs], smask)
                    if outOfDistributionMode in ("energy", "energy_lexical")
                    else tmaha[fold, idxs]
                    for fold in range(5)
                ]
            )
            limits = np.array([thresholds[fold] for fold in range(5)])[:, None]
            perFoldFlags = oodMatrix > limits
            if outOfDistributionMode == "energy_lexical" and vocabs:
                lexicalFlags = np.array(
                    [
                        [mondrianConformal.lexical_novelty(sheetRow["prompt"], vocabs.get(fold)) >= mondrianConformal.LEXICAL_OOD for sheetRow in srows]
                        for fold in range(5)
                    ]
                )
                perFoldFlags = perFoldFlags | lexicalFlags
            votes = perFoldFlags.sum(0)
            for sectionSet, vote in zip(sectionSets, votes, strict=True):
                sectionSet["ood"] = bool(vote >= 3)
        rescue = mondrianConformal.rescue_sheet_role(sectionSets, dataRowCount)
        rescue["sheet_id"], rescue["source"], rescue["expect_role"] = sheetId, source, expectRole
        sheetResults.append(rescue)
        if source == "development":
            developmentTotal += 1
            if rescue["role"] == expectRole:
                developmentOk += 1
            elif rescue["role"] == "other":
                developmentAbstain += 1
            else:
                developmentWrong += 1
        else:
            outOfDistributionTotal += 1
            if rescue["role"] == "other":
                outOfDistributionRejected += 1
            else:
                outOfDistributionFalse += 1
    return dict(
        dev_total=developmentTotal,
        dev_rescued_correct=developmentOk,
        dev_wrong_role=developmentWrong,
        dev_abstained=developmentAbstain,
        dev_rescue_rate=round(developmentOk / max(1, developmentTotal), 6),
        ood_total=outOfDistributionTotal,
        ood_rejected=outOfDistributionRejected,
        ood_false_rescues=outOfDistributionFalse,
        sheets=sheetResults,
    )


def run(
    root=None, challengeFolder=None, outOfDistributionMode="energy_lexical", alpha=mondrianConformal.ALPHA, useTemp=True, outPath=None
):
    from sampaguita.model.challengeRows import out_of_distribution_sheets
    from sampaguita.model.developmentRun import load_vocabs, qwen_arrays, qwen_section_arrays

    root = Path(root or MODEL / "multitaskRecipe")
    challengeFolder = (
        Path(challengeFolder)
        if challengeFolder
        else (root / "challenges" if (root / "challenges" / "perturb.npz").exists() else CHALLENGES)
    )
    rowsPath = root / "rows.jsonl" if (root / "rows.jsonl").exists() else MODEL / "rows.jsonl"
    rows = read(rowsPath)
    mask = mondrianConformal.allowed_mask(rows)
    qlogits, maha, baseCosine, valid = qwen_arrays(rows, root)
    vocabs = load_vocabs(root)
    rawProbabilities = mondrianConformal.softmax(qlogits, mask)
    temps = mondrianConformal.fold_temperatures(rows, qlogits, mask) if useTemp else None
    probs = mondrianConformal.scaled_softmax(qlogits, mask, temps, [row["fold"] for row in rows]) if temps else rawProbabilities
    fittedCalibration = calibration(rows, probs, valid)
    qwenEnergy = mondrianConformal.energy(qlogits, mask)
    outOfDistributionScores = qwenEnergy if outOfDistributionMode in ("energy", "energy_lexical") else maha
    thresholds = mondrianConformal.out_of_distribution_thresholds([row for row, isValid in zip(rows, valid, strict=True) if isValid], outOfDistributionScores[valid])
    inDistribution = [position for position, row in enumerate(rows) if valid[position] and row["label"]]
    inDistributionLabels = [mondrianConformal.INDEX[rows[rowIndex]["label"]] for rowIndex in inDistribution]
    report = dict(
        root=str(root),
        chal_dir=str(challengeFolder),
        rows_path=str(rowsPath),
        ood_mode=outOfDistributionMode,
        alpha=alpha,
        temperatures={str(fold): temperature for fold, temperature in temps.items()} if temps else None,
        calibration=dict(
            raw=mondrianConformal.calibration_metrics(rawProbabilities[inDistribution], inDistributionLabels),
            scaled=mondrianConformal.calibration_metrics(probs[inDistribution], inDistributionLabels),
        ),
    )
    prow, plog, pmaha, _ = challenge("perturb", challengeFolder)
    report["G7_perturbations"] = dict(
        v25p=perturbations(
            prow, decide(prow, plog, pmaha, fittedCalibration, thresholds, temps, outOfDistributionMode, alpha, vocabs)
        ),
    )
    orow, olog, omaha, obase = challenge("ood", challengeFolder)
    odec = decide(orow, olog, omaha, fittedCalibration, thresholds, temps, outOfDistributionMode, alpha, vocabs)
    accepted = sum(1 for decision in odec if decision["answer"] not in (None, NONE))
    captionOutOfDistribution = dict(
        placed=len(orow),
        v25p_rejected=len(orow) - accepted,
        v25p_rejection_rate=round((len(orow) - accepted) / len(orow), 6),
        v25p_flagged_ood=sum(decision["ood"] for decision in odec),
        v25p_flagged_mahalanobis=sum(decision["ood"] for decision in odec),
        auroc_mahalanobis=round(auroc(maha[inDistribution], omaha), 6),
        auroc_energy=round(auroc(qwenEnergy[inDistribution], [decision["energy"] for decision in odec]), 6),
        answers={str(answer): count for answer, count in Counter(decision["answer"] for decision in odec).items()},
    )
    if obase is not None and np.isfinite(baseCosine[inDistribution]).all():
        captionOutOfDistribution["auroc_base_cosine"] = round(auroc(baseCosine[inDistribution], obase), 6)
        if vocabs:
            inDistributionNovelty = [
                float(baseCosine[rowIndex]) + mondrianConformal.lexical_novelty(rows[rowIndex]["prompt"], vocabs.get(rows[rowIndex]["fold"]))
                for rowIndex in inDistribution
            ]
            outOfDistributionNovelty = [
                float(obase[position]) + mondrianConformal.lexical_novelty(orow[position]["prompt"], vocabs.get(orow[position]["fold"]))
                for position in range(len(orow))
            ]
            captionOutOfDistribution["auroc_novelty"] = round(auroc(inDistributionNovelty, outOfDistributionNovelty), 6)
    report["G6_ood"] = dict(
        sheets=dict(
            v25p=Counter(oodSheet["usable_blocks"] == 0 for oodSheet in out_of_distribution_sheets())[True],
            total=40,
        ),
        captions=captionOutOfDistribution,
    )
    urow, ulog, umaha, _ = challenge("unseen", challengeFolder)
    udec = decide(urow, ulog, umaha, fittedCalibration, thresholds, temps, outOfDistributionMode, alpha, vocabs)
    report["G5_unseen"] = dict(
        rows=[
            dict(id=row["id"], expect=row["expect"], v25p=decision["answer"])
            for row, decision in zip(urow, udec, strict=True)
        ],
        v25p_correct=sum(decision["answer"] == row["expect"] for row, decision in zip(urow, udec, strict=True)),
        v25p_wrong=sum(decision["answer"] not in (None, row["expect"]) for row, decision in zip(urow, udec, strict=True)),
    )
    decisions = {"v25p": load(MODEL / "decisions_v25p.json")}
    report["G5_zero_overlap"] = zero_overlap(rows, decisions)
    sectionLogits, sectionValid = qwen_section_arrays(rows, root, prefix="oof_sec")
    if sectionLogits is not None and sectionValid.all():
        from sampaguita.model.classNames import SECTIONS

        multitaskLogits, multitaskMahalanobis, _, _ = qwen_arrays(rows, root, prefix="oof_sec")
        multitaskEnergy = mondrianConformal.energy(multitaskLogits, mask)
        multitaskProbabilities = (
            mondrianConformal.scaled_softmax(multitaskLogits, mask, temps, [row["fold"] for row in rows])
            if temps
            else mondrianConformal.softmax(multitaskLogits, mask)
        )
        multitaskSets = mondrianConformal.sets(rows, multitaskProbabilities, fittedCalibration, alpha=alpha)
        sectionTemps = mondrianConformal.section_fold_temperatures(rows, sectionLogits)
        sectionRaw = mondrianConformal.softmax(sectionLogits, np.ones_like(sectionLogits, dtype=bool))
        sectionProbabilities = mondrianConformal.scaled_softmax(
            sectionLogits, np.ones_like(sectionLogits, dtype=bool), sectionTemps, [row["fold"] for row in rows]
        )
        sectionCalibration = mondrianConformal.SectionCalibration.fit(rows, sectionProbabilities)
        sectionSets = mondrianConformal.section_sets(rows, sectionProbabilities, sectionCalibration, alpha=alpha, respectRole=False)
        sectionIndices = [position for position, row in enumerate(rows) if row.get("section") in mondrianConformal.SECTION_INDEX]
        sectionLabels = [mondrianConformal.SECTION_INDEX[rows[rowIndex]["section"]] for rowIndex in sectionIndices]
        sectionPredictions = []
        for rowIndex in sectionIndices:
            row = rows[rowIndex]
            lexical = (
                mondrianConformal.lexical_novelty(row["prompt"], vocabs.get(row["fold"]))
                if outOfDistributionMode == "energy_lexical"
                else 0.0
            )
            isOutOfDistribution = multitaskEnergy[rowIndex] > thresholds[row["fold"]] or (
                outOfDistributionMode == "energy_lexical" and lexical >= mondrianConformal.LEXICAL_OOD
            )
            sectionPredictions.append(None if isOutOfDistribution else sectionSets[rowIndex]["section"])
        sectionScores = mondrianConformal.scores(sectionPredictions, [rows[rowIndex]["section"] for rowIndex in sectionIndices], list(SECTIONS))
        accountAblation = {}
        classes = [label for label in LABELS if label != NONE]
        for role in ("position", "performance"):
            roleIndices = [position for position, row in enumerate(rows) if row["role"] == role and row["label"]]
            roleAnswers = []
            for rowIndex in roleIndices:
                row = rows[rowIndex]
                lexical = (
                    mondrianConformal.lexical_novelty(row["prompt"], vocabs.get(row["fold"]))
                    if outOfDistributionMode == "energy_lexical"
                    else 0.0
                )
                isOutOfDistribution = multitaskEnergy[rowIndex] > thresholds[row["fold"]] or (
                    outOfDistributionMode == "energy_lexical" and lexical >= mondrianConformal.LEXICAL_OOD
                )
                roleAnswers.append(None if isOutOfDistribution else multitaskSets[rowIndex]["cls"])
            accountAblation[role] = mondrianConformal.scores(roleAnswers, [rows[rowIndex]["label"] for rowIndex in roleIndices], classes)
        report["G4_section_ablation"] = dict(
            section_head=dict(
                scores=sectionScores,
                wrong_upper=round(mondrianConformal.upper(sectionScores["wrong"], sectionScores["answered"]), 6),
                calibration=dict(
                    raw=mondrianConformal.calibration_metrics(sectionRaw[sectionIndices], sectionLabels),
                    scaled=mondrianConformal.calibration_metrics(sectionProbabilities[sectionIndices], sectionLabels),
                ),
            ),
            account_head_masked_meta=accountAblation,
        )
    if (Path(challengeFolder) / "split_adversarial.npz").exists():
        currentSplit, _ = _evaluate_split_arm(
            root, "split_adversarial", challengeFolder, outOfDistributionMode, alpha, useTemp
        )
        splitGates = dict(v25p=currentSplit)
        report["G7_split"] = splitGates
    titleRescueReport = _evaluate_title_rescue(rows, root, challengeFolder, thresholds, temps, outOfDistributionMode, alpha, vocabs)
    if titleRescueReport is not None:
        report["G6_title_rescue"] = titleRescueReport
    target = Path(outPath) if outPath else (OUT / "gates_learning.json")
    target.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf8")
    return report
