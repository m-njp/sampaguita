import re
from decimal import Decimal

from sampaguita.accounting.workbookPipeline import accepted
from sampaguita.core.policy import load_policy

LINES = load_policy().highlights
TOLERANCE = load_policy().tolerances["equationPesos"]
COLUMN = re.compile(r"[A-Z]+")


def row_of(cell):
    return COLUMN.sub("", cell)


def is_same_row(answer, gold):
    return answer["sheet"] == gold["sheet"] and row_of(answer["cell"]) in {row_of(gold["cell"]), row_of(gold.get("alternate") or gold["cell"])}


def is_right(result):
    return bool(result["accepted"] and result["class_ok"] and not result["wrong"])


def class_counts(pairs, wanted):
    right = sum(actual == predicted == wanted for actual, predicted in pairs)
    actual = sum(actual == wanted for actual, _ in pairs)
    returned = sum(predicted == wanted for _, predicted in pairs)
    return dict(tp=right, actual=actual, returned=returned, f1=2 * right / (actual + returned) if actual + returned else 0)


def macro(pairs):
    counts = {line: class_counts(pairs, line) for line in LINES}
    return dict(
        n=len(pairs),
        correct=sum(actual == predicted for actual, predicted in pairs),
        macro=sum(line["f1"] for line in counts.values()) / len(LINES),
        classes=counts,
    )


def pair_of(slot, result):
    line = slot.split("/")[1]
    return line if result["class_ok"] else "other", line


def printed_amount(pair, isCurrent):
    if not pair or (pair["unit"], pair["extraction"]) != ("PHP assumed", "pair") or pair["printed"] not in ("left", "right"):
        return None
    return pair["left" if isCurrent == (pair["printed"] == "left") else "right"]


def assess_answer(answer, gold, pair, year):
    if not accepted(answer):
        return {}
    value = Decimal(answer["value"])
    found = dict(
        class_ok=bool(gold and is_same_row(answer, gold)),
        wrong=not gold or Decimal(gold["value"]) != value,
        cell=answer["cell"],
        sheet=answer["sheet"],
        value=str(value),
        caption=answer["labels"],
        flags=[] if gold else ["unsupported"],
    )
    printed = printed_amount(pair, year == "2024")
    if printed is not None:
        found |= dict(pdf_value=printed, page=pair["page"])
        found["flags"] += ["PDF differs"] if Decimal(printed) != value else []
    return found


def check_balances(rows):
    checks = []
    for memberId, year in dict.fromkeys((slot.split("/")[0], slot.split("/")[2]) for slot in rows):
        triple = [rows[f"{memberId}/{line}/{year}"] for line in LINES[:3]]
        if not all(row["accepted"] for row in triple):
            continue
        assets, liabilities, equity = (Decimal(row["value"]) for row in triple)
        delta = assets - liabilities - equity
        checks.append(abs(delta) <= TOLERANCE)
        for row in triple:
            row["balance_residual"] = str(delta)
            row["flags"] += [] if checks[-1] else ["Balance identity fails"]
    return checks


def assess(pred, gold, pdf, audit):
    rows = {}
    for slot, answer in pred.items():
        memberId, line, year = slot.split("/")
        rows[slot] = dict(accepted=accepted(answer), status=answer["status"], audited=slot in audit, flags=[])
        rows[slot] |= assess_answer(answer, gold.get(slot), pdf.get((memberId, line)), year)
    checks = check_balances(rows)
    taken = [result for result in rows.values() if result["accepted"]]
    evaluated = {slot: result for slot, result in rows.items() if result["accepted"] and slot in audit}
    clean = [result for result in evaluated.values() if not result["flags"]]
    return rows, dict(
        slots=len(rows),
        source_checked=len(taken),
        correct=sum(map(is_right, taken)),
        flagged=sum(bool(result["flags"]) for result in taken),
        balance_checks=len(checks),
        balanced=sum(checks),
        pdf_checked=sum("pdf_value" in result for result in taken),
        pdf_different=sum("PDF differs" in result["flags"] for result in taken),
        audit=macro([pair_of(slot, result) for slot, result in evaluated.items()]),
        wrong=sum(result["wrong"] for result in evaluated.values()),
        unflagged=len(clean),
        silent=sum(result["wrong"] for result in clean),
    )
