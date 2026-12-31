"""A is last report's current column. B and C are this report's comparative and current."""

import re
from collections import Counter, defaultdict
from decimal import Decimal

from sampaguita.accounting import openingBalances
from sampaguita.core.shared import ARCHIVE, read, save
from sampaguita.readers.statementColumns import LINES


def source_rows():
    sheets = defaultdict(list)
    for source in read(ARCHIVE / "transfer_sheets.csv"):
        sheets[source["file"], source["sheet"]].append(source)
    cells = {
        (source["file"], source["line"], source["period"]): source
        for source in read(ARCHIVE / "book.csv")
    }
    checks = {
        (source["file"], source["line"], source["period"]): source
        for source in read(ARCHIVE / "cell_checks.csv")
    }
    transfers = {
        (source["file"], source["line"], source["period"]): source
        for source in read(ARCHIVE / "line_evidence.csv")
    }
    for record in read(ARCHIVE / "evidence.csv"):
        for period, side in (("C", "current"), ("B", "prior")):
            key = (record["workbook"], record["line"], period)
            bookCell = cells.get(key, {})
            meta = sheets[record["workbook"], record["sheet"]]
            statement = meta[0] if len(meta) == 1 else {}
            scope = (
                statement.get("scope", "unresolved") if record["workbook"] else "unavailable workbook"
            )
            if statement and (
                statement["kind"] != "fs_workbook"
                or statement["sheet_state"] != "visible"
                or statement["section"]
                != ("performance" if record["line"] in ("revenue", "expenses") else "position")
            ):
                scope = "ineligible statement"
            if record["book_" + side] != "":
                check = checks[key]
                if (
                    bookCell["value"] != record["book_" + side]
                    or bookCell["cell"] != record[side + "_cell"]
                    or bookCell["sheet"] != record["sheet"]
                    or bookCell["sha256"] != record["workbook_sha256"]
                    or check["reread"] != check["direct_xml"]
                    or bookCell["fiscal_year"] != str(int(record["year"]) - (period == "B"))
                ):
                    raise ValueError(key)
            source = transfers.get((record["file"], record["line"], period), {})
            adjustment = ""
            if source and source["classification"] in ("arithmetic only", "category stated"):
                if (
                    source["base_cell"] != bookCell["cell"]
                    or source["printed_total"] != record[side]
                    or source["workbook"] != record["workbook"]
                ):
                    raise ValueError("Town or year mismatch")
                adjustment = source["difference"]
            elif record[side + "_pdf_minus_book"] and not Decimal(record[side + "_pdf_minus_book"]):
                adjustment = "0.00"
            yield {
                field: record[field]
                for field in (
                    "town",
                    "year",
                    "line",
                    "file",
                    "sha256",
                    "page",
                    "raw",
                    "header",
                    "header_page",
                    "decision",
                    "current_side",
                    "workbook_used_for_order",
                    "workbook",
                    "workbook_sha256",
                    "sheet",
                    "workbook_headers",
                )
            } | {
                "period": period,
                "amount": record[side],
                "status": record[side + "_status"],
                "axis": record[side + "_axis"],
                "cell": record[side + "_cell"],
                "formula": bookCell.get("formula", ""),
                "base": record["book_" + side],
                "scope": scope,
                "scope_cells": statement.get("scope_cells", ""),
                "gap": record[side + "_pdf_minus_book"],
                "adjustment": adjustment,
                "transfer_cells": source.get("adjustment_cells", ""),
                "transfer_evidence": source.get("classification", ""),
                "closing_cell": source.get("closing_cell", ""),
                "closing_formula": source.get("closing_formula", ""),
            }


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


def build(sources):
    sourceIndex = {(source["town"], int(source["year"]), source["line"], source["period"]): source for source in sources}
    if len(sourceIndex) != len(sources):
        raise ValueError("Duplicate observation")
    out = []
    for town, year in sorted({(town, year) for town, year, _, _ in sourceIndex}):
        if (town, year - 1, LINES[0], "C") not in sourceIndex:
            continue
        group = {}
        for line in LINES:
            previousCurrent, thisComparative, thisCurrent = sourceIndex[town, year - 1, line, "C"], sourceIndex[town, year, line, "B"], sourceIndex[town, year, line, "C"]
            row = compare(previousCurrent, thisComparative, thisCurrent)
            older = sourceIndex[town, year - 1, line, "B"]["amount"]
            if row["revision"] and older and Decimal(older) == Decimal(thisComparative["amount"]):
                row["repeated_older_value"] = True
            group[line] = row
        for keys in (("assets", "liabilities", "equity"), ("revenue", "expenses")):
            amounts = [group[key]["revision"] for key in keys]
            if "" not in amounts and any(amounts) and amounts[0] == sum(amounts[1:]):
                for key in keys:
                    if group[key]["revision"]:
                        group[key]["link"] = (
                            "balanced position changes" if len(keys) == 3 else "unchanged net result"
                        )
        out.extend(group.values())
    return out


def exchanged_years(previousReport, thisReport, year):
    """Accounts whose two year columns look exchanged against the report before: this year repeats last year's figure.

    Each report maps an account to its amounts by year. Two accounts must agree and none may contradict them.
    """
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


def run():
    sources = list(source_rows())
    rows = build(sources)
    save("observations", sources)
    save("revisions", rows)
    save(
        "changed",
        [row for row in rows if row["revision"]],
        tuple(rows[0]) if rows else ("town", "year", "line"),
    )
    openingBalances.run(sources, rows)
    print("Consecutive comparisons", Counter(row["finding"] for row in rows), flush=True)
