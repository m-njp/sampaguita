import re
from decimal import Decimal


def delta(later, earlier):
    return Decimal(later) - Decimal(earlier) if "" not in (later, earlier) else ""


def comparable(observation):
    return (
        observation["scope"] == "consolidated"
        and bool(observation["cell"] and observation["axis"] and observation["scope_cells"] and observation["base"])
        and "[" not in observation["formula"]
    )


def compare(previousCurrent, thisComparative, thisCurrent):
    result = {
        "town": thisComparative["town"],
        "year": thisComparative["year"],
        "fiscal_year": int(thisComparative["year"]) - 1,
        "line": thisComparative["line"],
        "a": previousCurrent["amount"],
        "b": thisComparative["amount"],
        "c": thisCurrent["amount"],
        "revision": delta(thisComparative["amount"], previousCurrent["amount"]),
        "movement": delta(thisCurrent["amount"], thisComparative["amount"]),
        "total_change": delta(thisCurrent["amount"], previousCurrent["amount"]),
        "a_pdf": previousCurrent["file"],
        "a_page": previousCurrent["page"],
        "b_pdf": thisComparative["file"],
        "b_page": thisComparative["page"],
        "a_cell": previousCurrent["cell"],
        "b_cell": thisComparative["cell"],
        "c_cell": thisCurrent["cell"],
        "bases_comparable": all(comparable(observation) for observation in (previousCurrent, thisComparative)),
        "base_change": "",
        "a_basis": previousCurrent["scope"],
        "b_basis": thisComparative["scope"],
        "a_gap": previousCurrent["gap"],
        "b_gap": thisComparative["gap"],
        "a_adjustment": previousCurrent["adjustment"],
        "b_adjustment": thisComparative["adjustment"],
        "presentation_change": "",
        "unresolved": "",
        "restatement": "not established",
        "link": "",
        "repeated_older_value": False,
    }
    revision = result["revision"]
    if result["bases_comparable"]:
        result["base_change"] = delta(thisComparative["base"], previousCurrent["base"])
        if revision != "":
            result["presentation_change"] = Decimal(thisComparative["adjustment"] or 0) - Decimal(previousCurrent["adjustment"] or 0)
            result["unresolved"] = revision - result["base_change"] - result["presentation_change"]
    if revision == "":
        state = "held reading"
    elif not revision:
        state = "same printed amount"
    elif not result["bases_comparable"]:
        state = "insufficient workbook evidence"
    elif any(observation["adjustment"] == "" for observation in (previousCurrent, thisComparative)):
        state = "unexplained discrepancy"
    elif result["presentation_change"]:
        state = (
            "base and presentation changed" if result["base_change"] else "transfer presentation match"
        )
    else:
        state = "workbook revision"
        year = str(result["fiscal_year"])
        if thisComparative["decision"] == "as printed" and re.fullmatch(
            rf"(?i)(?:particulars |accounts )?(?:{thisComparative['year']} )?{year} \(?(?:as )?restated\)?(?: {thisComparative['year']})?",
            thisComparative["header"].strip(),
        ):
            result["restatement"] = "explicit comparative restatement"
    return result | {"finding": state}


def exchanged_years(previousReport, thisReport, year):
    exchanged = []
    for account, amounts in thisReport.items():
        earlier = previousReport.get(account, {}).get(year - 1)
        current, comparative = amounts.get(year), amounts.get(year - 1)
        if not earlier or current is None or comparative is None or current == comparative:
            continue
        if comparative == earlier:
            return []
        if current == earlier:
            exchanged.append(account)
    return exchanged if len(exchanged) > 1 else []
