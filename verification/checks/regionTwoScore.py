import json
from collections import Counter, defaultdict
from decimal import Decimal

from sampaguita.clues.graphReadings import saved_readings
from sampaguita.core.policy import load_policy
from sampaguita.core.shared import ARCHIVE, RESULTS, display, number, read
from sampaguita.model.faceStatementOntology import CLASS
from sampaguita.structure.workbookPanels import cagayan_books, structure

OUT = RESULTS / "graphBinder" / "regionTwo.json"
PESO = load_policy().tolerances["summaryPesos"]
SAME = "same as the summary"
TRANSFERS = dict(revenue="transfer_in", expense="transfer_out")
WITH_TRANSFERS = "same once the transfers are added"
BOTH = "both readers find another amount in the workbook"
OTHER = "only the model finds another amount"
BLANK = "left blank"


def amounts_named(workbook, sheets, named):
    year, found = workbook["report_year"], defaultdict(set)
    blocks, _ = structure(workbook, sheets, year)
    rows = {(block["sheet"], row["row"]): row for block in blocks for row in block["rows"]}
    for sheet, row, account in named:
        cells = rows[sheet, row]["amounts"].get(year, {}).get("cells", []) if (sheet, row) in rows else []
        if len(cells) == 1:
            found[account].add(display(number(cells[0])))
    return {account: amounts.pop() for account, amounts in found.items() if len(amounts) == 1}


def verdict(amounts, row):
    account, printed = CLASS[row["line"]], Decimal(row["current"])
    amount, transfer = amounts.get(account), amounts.get(TRANSFERS.get(account))
    if amount is None:
        return BLANK
    if abs(amount - printed) <= PESO:
        return SAME
    if transfer and abs(amount + abs(transfer) - printed) <= PESO:
        return WITH_TRANSFERS
    return BOTH if row["book_current"] and abs(amount - Decimal(row["book_current"])) <= PESO else OTHER


def score():
    readings = saved_readings()
    printed = defaultdict(list)
    for row in read(ARCHIVE / "evidence.csv"):
        if row["current"]:
            printed[row["town"], int(row["year"])].append(row)
    counts, lines, compared, different = Counter(), defaultdict(Counter), 0, []
    for workbook, sheets in cagayan_books():
        summary = printed[workbook["town"], workbook["report_year"]]
        if workbook["book_sha"] not in readings or not summary:
            continue
        compared += 1
        amounts = amounts_named(workbook, sheets, readings[workbook["book_sha"]]["named"])
        for row in summary:
            outcome = verdict(amounts, row)
            counts[outcome] += 1
            lines[row["line"]][outcome] += 1
            if outcome in (BOTH, OTHER):
                different.append(dict(town=row["town"], year=int(row["year"]), line=row["line"], summary=row["current"], model=str(amounts[CLASS[row["line"]]]), outcome=outcome))
    return dict(workbooks=compared, towns=len({item for item, _ in printed}), figures=counts.total(), outcomes=counts, lines=lines, different=different)


def run():
    result = score()
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return result
