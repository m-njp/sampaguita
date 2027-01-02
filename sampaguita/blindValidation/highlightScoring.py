import hashlib
from decimal import Decimal

from sampaguita.core.policy import load_policy

LINES = load_policy().highlights
TOLERANCE = load_policy().tolerances["equationPesos"]


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def sample(rows):
    return sorted(rows, key=lambda slotKey: digest("proof4|" + slotKey))[:300]


def accepted(answer):
    return bool(answer.get("cell") and answer.get("checked"))


def macro(pairs):
    counts = {}
    for line in LINES:
        truePositives = sum(actualLine == predictedLine == line for actualLine, predictedLine in pairs)
        actual = sum(actualLine == line for actualLine, predictedLine in pairs)
        returned = sum(predictedLine == line for actualLine, predictedLine in pairs)
        counts[line] = dict(
            tp=truePositives,
            actual=actual,
            returned=returned,
            f1=2 * truePositives / (actual + returned) if actual + returned else 0,
        )
    return dict(
        n=len(pairs),
        correct=sum(actualLine == predictedLine for actualLine, predictedLine in pairs),
        macro=sum(lineCounts["f1"] for lineCounts in counts.values()) / len(LINES),
        classes=counts,
    )


def assess(pred, gold, pdf, audit):
    rows = {}
    for slotKey, answer in pred.items():
        memberId, line, year = slotKey.split("/")
        goldAnswer = gold.get(slotKey)
        result = rows[slotKey] = dict(accepted=accepted(answer), status=answer["status"], audited=slotKey in audit, flags=[])
        if not accepted(answer):
            continue
        value = Decimal(answer["value"])
        classOk = bool(
            goldAnswer
            and answer["sheet"] == goldAnswer["sheet"]
            and answer["cell"].lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
            in [cellAddress.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for cellAddress in [goldAnswer["cell"], goldAnswer.get("alternate", "")]]
        )
        result.update(
            class_ok=classOk,
            wrong=not goldAnswer or Decimal(goldAnswer["value"]) != value,
            cell=answer["cell"],
            sheet=answer["sheet"],
            value=str(value),
            caption=answer["labels"],
        )
        if not goldAnswer:
            result["flags"].append("unsupported")
        pdfRow = pdf.get((memberId, line))
        if (
            pdfRow
            and pdfRow["unit"] == "PHP assumed"
            and pdfRow["extraction"] == "pair"
            and pdfRow["printed"] in ("left", "right")
        ):
            left = (year == "2024") == (pdfRow["printed"] == "left")
            result["pdf_value"] = pdfRow["left" if left else "right"]
            result["page"] = pdfRow["page"]
            if Decimal(result["pdf_value"]) != value:
                result["flags"].append("PDF differs")
    checks = []
    for slotKey, result in rows.items():
        memberId, line, year = slotKey.split("/")
        if line != "assets":
            continue
        positionTriple = [rows[f"{memberId}/{line}/{year}"] for line in LINES[:3]]
        if all(positionRow["accepted"] for positionRow in positionTriple):
            answer, comparativeValue, currentValue = (Decimal(positionRow["value"]) for positionRow in positionTriple)
            delta = answer - comparativeValue - currentValue
            checks.append(abs(delta) <= TOLERANCE)
            for positionRow in positionTriple:
                positionRow["balance_residual"] = str(delta)
                if abs(delta) > TOLERANCE:
                    positionRow["flags"].append("Balance identity fails")
    acceptedRows = {rowKey: result for rowKey, result in rows.items() if result["accepted"]}
    evaluated = {rowKey: result for rowKey, result in acceptedRows.items() if rowKey in audit}
    pairs = [
        (rowKey.split("/")[1] if result["class_ok"] else "other", rowKey.split("/")[1]) for rowKey, result in evaluated.items()
    ]
    clean = [result for result in evaluated.values() if not result["flags"]]
    return rows, dict(
        slots=len(rows),
        source_checked=len(acceptedRows),
        correct=sum(result["class_ok"] and not result["wrong"] for result in acceptedRows.values()),
        flagged=sum(bool(result["flags"]) for result in acceptedRows.values()),
        balance_checks=len(checks),
        balanced=sum(checks),
        pdf_checked=sum("pdf_value" in result for result in rows.values()),
        pdf_different=sum("PDF differs" in result["flags"] for result in rows.values()),
        audit=macro(pairs),
        wrong=sum(result["wrong"] for result in evaluated.values()),
        unflagged=len(clean),
        silent=sum(result["wrong"] for result in clean),
    )
