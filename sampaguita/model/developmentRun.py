"""Development (non-blind) run of Sampaguita 2.5P on the Region I panel."""

import json
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path

import numpy as np

from sampaguita.accounting import workbookPipeline
from sampaguita.model import mondrianConformal
from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.faceStatementOntology import CLASS, EXPANDED
from sampaguita.model.trainingRows import read
from sampaguita.structure.workbookPanels import PANEL, development_books, load, structure

OUT = Path("results/dashboard/development")
MODEL = Path("artifacts/model")
ARMS = {
    "rules": dict(tiers=("alias", "pattern"), learned=None),
    "v25p": dict(
        tiers=("alias", "pattern", "model"),
        learned="qwen",
        root=MODEL / "multitaskRecipe",
        rows=MODEL / "multitaskRecipe" / "rows.jsonl",
        ood="energy_lexical",
        alpha=mondrianConformal.ALPHA,
        temp=True,
        section_head=True,
    ),
}


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, default=str, indent=1, allow_nan=False
    ).encode()


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(value))


def qwen_arrays(rows, root=MODEL, prefix="oof"):
    index = {row["id"]: position for position, row in enumerate(rows)}
    logits = np.zeros((len(rows), len(LABELS)), dtype=np.float64)
    maha = np.full(len(rows), np.inf)
    baseCosine = np.full(len(rows), np.nan)
    valid = np.zeros(len(rows), dtype=bool)
    for fold in range(5):
        foldArrays = np.load(root / f"{prefix}{fold}.npz")
        rowIndices = [index[rowId] for rowId in foldArrays["ids"].tolist()]
        logits[rowIndices] = foldArrays["logits"].astype(np.float64)
        maha[rowIndices] = foldArrays["maha"]
        if "base_cos" in foldArrays.files:
            baseCosine[rowIndices] = foldArrays["base_cos"]
        valid[rowIndices] = True
    return logits, maha, baseCosine, valid


def qwen_section_arrays(rows, root=MODEL, prefix="oof_sec"):
    from sampaguita.model.classNames import SECTIONS

    index = {row["id"]: position for position, row in enumerate(rows)}
    sectionLogits = np.zeros((len(rows), len(SECTIONS)), dtype=np.float64)
    valid = np.zeros(len(rows), dtype=bool)
    for fold in range(5):
        arrayPath = Path(root) / f"{prefix}{fold}.npz"
        if not arrayPath.exists():
            return None, valid
        foldArrays = np.load(arrayPath)
        if "sec_logits" not in foldArrays.files:
            return None, valid
        rowIndices = [index[rowId] for rowId in foldArrays["ids"].tolist()]
        sectionLogits[rowIndices] = foldArrays["sec_logits"].astype(np.float64)
        valid[rowIndices] = True
    return sectionLogits, valid


def load_vocabs(root=MODEL):
    out = {}
    for fold in range(5):
        vocabularyPath = Path(root) / f"fold{fold}" / "vocab.json"
        if vocabularyPath.exists():
            out[fold] = set(json.loads(vocabularyPath.read_text(encoding="ascii")))
    return out


def learned_layer(
    kind, rows, root=MODEL, alpha=mondrianConformal.ALPHA, outOfDistributionMode="energy_lexical", temp=True, sectionHead=False
):
    mask = mondrianConformal.allowed_mask(rows)
    temps = None
    energy = np.full(len(rows), np.nan)
    baseCosine = np.full(len(rows), np.nan)
    vocabs = {}
    rawProbabilities = None
    if kind == "qwen":
        logits, maha, baseCosine, valid = qwen_arrays(rows, root)
        energy = mondrianConformal.energy(logits, mask)
        vocabs = load_vocabs(root)
        rawProbabilities = mondrianConformal.softmax(logits, mask)
        if temp:
            temps = mondrianConformal.fold_temperatures(rows, logits, mask)
            probs = mondrianConformal.scaled_softmax(logits, mask, temps, [row["fold"] for row in rows])
        else:
            probs = rawProbabilities
    outOfDistributionScore = energy if outOfDistributionMode in ("energy", "energy_lexical") else maha
    calibrationRows = [row for row, isValid in zip(rows, valid, strict=True) if isValid and row["label"]]
    calibrationProbabilities = probs[[position for position, row in enumerate(rows) if valid[position] and row["label"]]]
    calibration = mondrianConformal.Calibration.fit(calibrationRows, calibrationProbabilities)
    thresholds = mondrianConformal.out_of_distribution_thresholds([row for row, isValid in zip(rows, valid, strict=True) if isValid], outOfDistributionScore[valid])
    sets = mondrianConformal.sets(rows, probs, calibration, alpha=alpha)
    out = {}
    for position, (row, predictionSet) in enumerate(zip(rows, sets, strict=True)):
        if not valid[position]:
            predictionSet = dict(set=[], cls=None, top=None, p=0.0, pvalue=0.0)
        lexical = (
            mondrianConformal.lexical_novelty(row["prompt"], vocabs.get(row["fold"]))
            if outOfDistributionMode == "energy_lexical"
            else 0.0
        )
        predictionSet["ood"] = bool(
            valid[position]
            and (
                outOfDistributionScore[position] > thresholds[row["fold"]]
                or (outOfDistributionMode == "energy_lexical" and lexical >= mondrianConformal.LEXICAL_OOD)
            )
        )
        predictionSet["maha"] = round(float(maha[position]), 4) if np.isfinite(maha[position]) else None
        if np.isfinite(energy[position]):
            predictionSet["energy"] = round(float(energy[position]), 4)
        if np.isfinite(baseCosine[position]):
            predictionSet["base_cos"] = round(float(baseCosine[position]), 6)
        if outOfDistributionMode == "energy_lexical":
            predictionSet["lexical_novelty"] = round(float(lexical), 4)
        out[row["id"]] = predictionSet
    sectionReport = None
    if kind == "qwen" and sectionHead:
        sectionLogits, sectionValid = qwen_section_arrays(rows, root, prefix="oof_sec")
        if sectionLogits is not None and sectionValid.all():
            from sampaguita.model.classNames import SECTIONS

            sectionMaskAll = np.ones_like(sectionLogits, dtype=bool)
            sectionRawProbabilities = mondrianConformal.softmax(sectionLogits, sectionMaskAll)
            sectionTemps = mondrianConformal.section_fold_temperatures(rows, sectionLogits)
            sectionProbabilities = mondrianConformal.scaled_softmax(sectionLogits, sectionMaskAll, sectionTemps, [row["fold"] for row in rows])
            sectionCalibration = mondrianConformal.SectionCalibration.fit(rows, sectionProbabilities)
            sectionDecisionsUnmasked = mondrianConformal.section_sets(rows, sectionProbabilities, sectionCalibration, alpha=alpha, respectRole=False)
            sectionMaskRole = mondrianConformal.section_allowed_mask(rows, respectRole=True)
            sectionRoleProbabilities = mondrianConformal.scaled_softmax(
                sectionLogits, sectionMaskRole, sectionTemps, [row["fold"] for row in rows]
            )
            sectionDecisionsRole = mondrianConformal.section_sets(rows, sectionRoleProbabilities, sectionCalibration, alpha=alpha, respectRole=True)
            for row, roleDecision in zip(rows, sectionDecisionsRole, strict=True):
                if not out[row["id"]]["ood"] and roleDecision["section"]:
                    out[row["id"]]["pred_section"] = roleDecision["section"]
                    out[row["id"]]["pred_section_p"] = roleDecision["p"]
            sectionIndices = [position for position, row in enumerate(rows) if row.get("section") in mondrianConformal.SECTION_INDEX]
            sectionLabels = [mondrianConformal.SECTION_INDEX[rows[rowIndex]["section"]] for rowIndex in sectionIndices]
            sectionTruth = [rows[rowIndex]["section"] for rowIndex in sectionIndices]
            sectionPredictions = [
                None if out[rows[rowIndex]["id"]]["ood"] else sectionDecisionsUnmasked[rowIndex]["section"] for rowIndex in sectionIndices
            ]
            sectionScores = mondrianConformal.scores(sectionPredictions, sectionTruth, list(SECTIONS))
            sectionReport = dict(
                temperatures={str(fold): temperature for fold, temperature in sectionTemps.items()},
                scores=sectionScores,
                wrong_upper=round(mondrianConformal.upper(sectionScores["wrong"], sectionScores["answered"]), 6),
                calibration=dict(
                    raw=mondrianConformal.calibration_metrics(sectionRawProbabilities[sectionIndices], sectionLabels),
                    scaled=mondrianConformal.calibration_metrics(sectionProbabilities[sectionIndices], sectionLabels),
                ),
            )
    answered = [
        dict(out[row["id"]], cls=None if out[row["id"]]["ood"] else out[row["id"]]["cls"]) for row in rows
    ]
    labelled = [position for position, row in enumerate(rows) if valid[position] and row["label"]]
    labelIndices = [mondrianConformal.INDEX[rows[rowIndex]["label"]] for rowIndex in labelled]
    calibrationMetrics = dict(
        raw=mondrianConformal.calibration_metrics(rawProbabilities[labelled], labelIndices),
        scaled=mondrianConformal.calibration_metrics(probs[labelled], labelIndices),
    )
    risk = mondrianConformal.risk([rows[rowIndex] for rowIndex in labelled], [answered[rowIndex] for rowIndex in labelled])
    report = dict(
        kind=kind,
        root=str(root),
        alpha=alpha,
        ood_mode=outOfDistributionMode,
        temperatures={str(fold): temperature for fold, temperature in temps.items()} if temps else None,
        calibration=calibrationMetrics,
        section_head=sectionReport,
        class_risk=mondrianConformal.CLASS_RISK,
        role_risk=mondrianConformal.ROLE_RISK,
        min_accepted=mondrianConformal.MIN_ACCEPTED,
        ood_quantile=mondrianConformal.OOD_QUANTILE,
        ood_thresholds={str(fold): threshold for fold, threshold in thresholds.items()},
        calibration_labels={label: calibration.count(label) for label in LABELS},
        risk=risk,
        learning=learning(rows, answered, out, valid),
    )
    return out, report


def learning(rows, answered, raw, valid):
    report = {}
    for role in ("position", "performance"):
        classes = [label for label in LABELS if label != NONE]
        mine = [position for position, row in enumerate(rows) if row["role"] == role]
        new = [rowIndex for rowIndex in mine if rows[rowIndex]["label"]]
        sizes = Counter(len(raw[rows[rowIndex]["id"]]["set"]) for rowIndex in new if valid[rowIndex])
        covered = Counter()
        for rowIndex in new:
            covered[rows[rowIndex]["label"], rows[rowIndex]["label"] in raw[rows[rowIndex]["id"]]["set"]] += 1
        perClassCoverage = {
            label: round(covered[label, True] / (covered[label, True] + covered[label, False]), 4)
            for label in LABELS
            if covered[label, True] + covered[label, False]
        }
        report[role] = dict(
            new_labels=mondrianConformal.scores(
                [answered[rowIndex]["cls"] for rowIndex in new], [rows[rowIndex]["label"] for rowIndex in new], classes
            ),
            answered_rate=round(sum(answered[rowIndex]["cls"] is not None for rowIndex in new) / max(1, len(new)), 6),
            answered=sum(answered[rowIndex]["cls"] is not None for rowIndex in new),
            labelled=len(new),
            empty_sets=sizes.get(0, 0),
            set_sizes={str(setSize): sizeCount for setSize, sizeCount in sorted(sizes.items())},
            ood_rejected=sum(raw[rows[rowIndex]["id"]]["ood"] for rowIndex in new),
            per_class_coverage=perClassCoverage,
        )
    return report


def panel():
    inventory = load(PANEL / "inventory.json")
    books = development_books()
    base = {}
    for workbook in inventory:
        ident = str(workbook["id"])
        base.update(workbookPipeline.baseline(workbook, *books[ident][1:]) if ident in books else workbookPipeline.missing(workbook))
    data = canonical(base)
    if data != (PANEL / "deterministic.json").read_bytes():
        raise SystemExit("The first pass does not reproduce results/regionOnePanel/deterministic.json")
    return inventory, books, json.loads(data)


def run_arm(arm, inventory, books, base, decisions=None, eligible=()):
    armConfig = ARMS[arm]
    pred, wide, reasons, accounts = {}, {}, Counter(), {}
    for workbook in inventory:
        ident = str(workbook["id"])
        if ident not in books:
            pred.update({slotKey: answer for slotKey, answer in base.items() if slotKey.startswith(ident + "/")})
            continue
        _, sheets, raw = books[ident]
        blocks, _ = structure(workbook, sheets)
        if decisions:
            if armConfig.get("section_head"):
                for block in blocks:
                    if block.get("status") == "ok" and block["role"] in ("position", "performance"):
                        for row in block["rows"]:
                            if not row["section"]:
                                predictedSection = (decisions.get(row["id"]) or {}).get("pred_section")
                                if predictedSection:
                                    row["section"] = predictedSection
                                    row["section_source"] = "model"
            workbookPipeline.annotate(blocks, decisions)
        decided = workbookPipeline.extract(workbook, blocks, base, raw, armConfig["tiers"], tuple(CLASS.values()), eligible)
        merged = workbookPipeline.merge(workbook, base, decided)
        pred.update(merged)
        reasons.update(answer.get("reason") for answer in merged.values() if not workbookPipeline.accepted(answer))
        more = workbookPipeline.extract(workbook, blocks, base, raw, armConfig["tiers"], EXPANDED, eligible)
        wide.update(workbookPipeline.expanded(workbook, more))
        for block in blocks:
            if block.get("status") == "ok" and block["role"] in ("position", "performance"):
                for row in block["rows"]:
                    account = row.get("account") or {}
                    accounts[row["id"]] = dict(
                        ident=ident,
                        caption=row["caption"],
                        role=block["role"],
                        section=row["section"],
                        subsection=row["subsection"],
                        cls=account.get("cls"),
                        tier=account.get("tier"),
                        model=(row.get("model") or {}).get("cls"),
                    )
    return pred, wide, reasons, accounts


def score_expanded(wide, gold, slots):
    rows, out = {}, Counter()
    for slotKey in slots:
        prediction, goldAnswer = wide.get(slotKey, {}), gold.get(slotKey)
        filled = bool(prediction.get("cell"))
        if goldAnswer is None:
            verdict = "wrong (value where gold says not printed)" if filled else "correct abstention"
        elif not filled:
            verdict = "silent (abstained, value available)"
        elif Decimal(prediction["value"]) == Decimal(goldAnswer["value"]):
            verdict = "correct"
        else:
            verdict = "wrong peso"
        out[verdict] += 1
        rows[slotKey] = dict(
            verdict=verdict,
            filled=filled,
            tier=prediction.get("tier"),
            evidence=prediction.get("evidence"),
            cell_match=filled and goldAnswer is not None and prediction["cell"] in (goldAnswer["cell"], goldAnswer.get("alternate")),
        )
    filled = sum(row["filled"] for row in rows.values())
    wrong = out["wrong peso"] + out["wrong (value where gold says not printed)"]
    return dict(
        counts=dict(sorted(out.items())),
        filled=filled,
        wrong=wrong,
        audited=len(slots),
        wrong_rate_of_filled=round(wrong / max(1, filled), 6),
        wrong_upper=round(mondrianConformal.upper(wrong, filled), 6),
        rows=rows,
    )


def fills(wide):
    filled = Counter(slotKey.split("/")[1] for slotKey, answer in wide.items() if answer.get("cell"))
    tiers = Counter(answer.get("evidence") or answer.get("tier") for answer in wide.values() if answer.get("cell"))
    learned = sum(1 for answer in wide.values() if answer.get("cell") and answer.get("tier") in workbookPipeline.LEARNED)
    unverified = sum(1 for answer in wide.values() if answer.get("reason") == "unverified")
    return dict(
        total=sum(filled.values()),
        slots=len(wide),
        by_class=dict(sorted(filled.items())),
        by_evidence=dict(tiers),
        learned=learned,
        unverified=unverified,
    )


NAMED = {
    "prepayments and deferred charges": ("not", "inventories"),
    "shares, grants and donations": ("none", None),
    "personal services": ("is", "personnel"),
    "personnel services": ("is", "personnel"),
    "cash and cah equivalents": ("is", "cash"),
    "cash and cash equivalents": ("is", "cash"),
    "receivables": ("is", "receivable"),
}


def named(accounts):
    out = {}
    for caption, (rule, cls) in NAMED.items():
        hits = []
        for accountKey, account in accounts.items():
            if " ".join((account["caption"] or "").lower().split()) != caption:
                continue
            if caption == "receivables" and account["subsection"] == "noncurrent":
                continue
            got = account["cls"] if account["cls"] in EXPANDED else None
            ok = got != cls if rule == "not" else got is None if rule == "none" else got == cls
            hits.append(dict(row=accountKey, ident=account["ident"], got=account["cls"], tier=account["tier"], ok=ok))
        out[caption] = dict(
            rule=f"{rule} {cls or ''}".strip(),
            occurrences=len(hits),
            correct=sum(hit["ok"] for hit in hits),
            rows=hits,
        )
    return out


def develop(arms=("rules", "v25p")):
    from sampaguita.blindValidation.expandedGoldAudit import check_seal
    from sampaguita.blindValidation.highlightScoring import assess, sample

    check_seal()
    expandedGold = load(OUT / "expanded_gold.json")
    slots = load(OUT / "auditPackage" / "slots.json")["slots"]["expanded"]
    gold = load(PANEL / "review.json")
    pdf = {(row["town"], row["line"]): row for row in load(PANEL / "pdf.json")}
    audit = set(sample(gold))
    inventory, books, base = panel()
    rowsDefault = read()
    rowsCache = {MODEL / "rows.jsonl": rowsDefault}
    summary = {}
    namedAll = {}
    for arm in arms:
        startTime = time.perf_counter()
        decisions, report, eligible = None, None, ()
        armConfig = ARMS[arm]
        if armConfig["learned"]:
            armRoot = armConfig.get("root", MODEL)
            armRowsPath = armConfig.get("rows", MODEL / "rows.jsonl")
            if armRowsPath not in rowsCache:
                rowsCache[armRowsPath] = read(armRowsPath)
            decisions, report = learned_layer(
                armConfig["learned"],
                rowsCache[armRowsPath],
                root=armRoot,
                alpha=armConfig.get("alpha", mondrianConformal.ALPHA),
                outOfDistributionMode=armConfig.get("ood", "energy"),
                temp=armConfig.get("temp", True),
                sectionHead=armConfig.get("section_head", False),
            )
            eligible = tuple(report["risk"]["eligible"])
            dump(OUT / f"learned_{arm}.json", report)
            dump(MODEL / f"decisions_{arm}.json", decisions)
        pred, wide, reasons, accounts = run_arm(arm, inventory, books, base, decisions, eligible)
        metrics = assess(pred, gold, pdf, audit)[1]
        census = assess(pred, gold, pdf, set(gold))[1]
        dump(OUT / "predictions" / f"{arm}.json", pred)
        dump(OUT / "predictions" / f"{arm}_expanded.json", wide)
        namedAll[arm] = named(accounts)
        summary[arm] = dict(
            highlights=_brief(metrics, census),
            abstentions=dict(sorted(reasons.items())),
            expanded=fills(wide),
            expanded_audit=score_expanded(wide, expandedGold, slots),
            seconds=round(time.perf_counter() - startTime, 1),
            eligible=list(eligible),
        )
        print(
            arm, json.dumps({field: summary[arm][field] for field in ("highlights", "expanded")}, default=str)[:1500]
        )
        print("   audit", summary[arm]["expanded_audit"]["counts"])
    dump(OUT / "named.json", namedAll)
    dump(OUT / "ladder.json", summary)
    return summary


def _brief(metrics, census):
    return dict(
        correct=census["correct"],
        silent=census["silent"],
        wrong=census["wrong"],
        unflagged=census["unflagged"],
        available=census.get("available"),
        audit_macro=metrics["audit"]["macro"],
        source_checked=metrics["source_checked"],
    )
