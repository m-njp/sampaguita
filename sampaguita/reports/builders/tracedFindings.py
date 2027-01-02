import json
from decimal import Decimal
from pathlib import Path

from sampaguita.accounting import tableSlips
from sampaguita.accounting.summaryGaps import CORRECTED, EARLIER, GAPS, LATER, OPEN
from sampaguita.core.policy import load_policy
from sampaguita.core.shared import CENT
from sampaguita.reports.builders.leadWording import line_name

ONE_PESO = load_policy().tolerances["summaryPesos"]
SLIPS = Path("reference/tracedSlips.json")
SUMMARIES = Path("data/towns")
PROVINCE = "Cagayan"
SMALLEST = 1_000_000
ADD_UP, AGAINST, QUESTION = "Does Not Add Up", "Summary and Workbook Differ", "Needs an Explanation"
LINES = {"assets": "Assets", "liabilities": "Liabilities", "equity": "Equity", "revenue": "Income", "expenses": "Expenses"}
REVIEWED = "Reviewed by AI, not by an accountant."
FOUND = "Found by Sampaguita, not checked by an accountant."
SMALLEST_SLIP = 5_000
MOST_LINES = 9
SHORTEST_NAME = 2


def money(amount):
    return Decimal(str(amount)).quantize(CENT)


def read(path):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else []


def printed_amounts(workbooks):
    return {(figure["sheet"].strip(), figure["cell"], abs(money(figure["amount"]))): figure["file"] for workbook in workbooks for figure in workbook["figures"]}


def slip(item, file):
    parts = [(name, money(amount), cell) for name, amount, cell in item["parts"]]
    total = sum(amount for _, amount, _ in parts)
    rows = [("", *part) for part in parts]
    if "printed" in item:
        printed = money(item["printed"])
        gap = printed - total
        rows += [("total", "Should Be", total, ""), ("total", "Printed", printed, item["cell"]), ("gap", "Difference", gap, "")]
    else:
        gap = total
        rows.append(("gap", "Difference", gap, ""))
    group = QUESTION if item.get("open") else ADD_UP
    return dict(group=group, name=item["name"], gap=gap, place=item["sheet"], rows=rows, words=item["cause"], files=[file])


def gap_words(item):
    if item["terms"]:
        signs = {term["sign"] for term in item["terms"]}
        these = line_name(item["terms"][0]["caption"]) if len(item["terms"]) == 1 else "the amounts below"
        does = "also counts" if signs == {1} else "leaves out" if signs == {-1} else "adds or leaves out"
        later = item["nextSummary"]
        isCorrected = later is not None and abs(money(later) - money(item["workbook"])) <= ONE_PESO
        return f"The summary {does} {these}." + (" The next summary prints the workbook's amount instead." if isCorrected else "")
    if item["answer"] == CORRECTED:
        return item["note"] or f"The next summary prints ₱{item['nextSummary']:,.2f} instead."
    if item["answer"] in (EARLIER, LATER):
        return item["note"]
    return "Nothing in the workbook explains the difference."


def summary_gap(item, file):
    name = LINES[item["line"]] + (f" of {item['year']}" if item["side"] == "prior" else "")
    sheet, _, cell = item["workbookPlace"].rpartition(" ")
    rows = [("", "Workbook", money(item["workbook"]), cell)]
    rows += [("", term["caption"], money(term["amount"]) * term["sign"], term["place"].removeprefix(f"{sheet} ")) for term in item["terms"]]
    if item["terms"] and money(item["left"]):
        rows.append(("", "Small Slip", money(item["left"]), ""))
    rows += [("total", "Summary", money(item["summary"]), item["summaryPlace"]), ("gap", "Difference", money(item["gap"]), "")]
    group = QUESTION if item["answer"] == OPEN else AGAINST
    files = [file, (SUMMARIES / item["file"]).as_posix()]
    return dict(group=group, name=name, gap=money(item["gap"]), place=sheet, rows=rows, words=gap_words(item), files=files)


def pesos(centavos):
    return Decimal(centavos) / 100


def line_of(line):
    name = line_name(line["label"]) if len(line["label"]) > SHORTEST_NAME else "the amount"
    return f"{name}, ₱{abs(pesos(line['amount'])):,.2f} in {line['cell']}"


def slip_words(item):
    places = item["places"]
    first = line_of(places[0]) if places else ""
    words = {
        tableSlips.LEFT_OUT: f"The total leaves out {first}.",
        tableSlips.OTHER_ROWS: f"The formula leaves out {first}, which the other columns count.",
        tableSlips.TWICE: f"The total counts one line twice: {first}.",
        tableSlips.FULL: "The balance repeats the full amount, as if nothing had been subtracted.",
        tableSlips.ADDED: f"The balance adds {line_name(item['parts'][-1]['label'])} instead of subtracting it.",
        tableSlips.ZERO: "The balance is printed as zero.",
        tableSlips.SAME_AMOUNT: f"The difference is exactly the same as {first}.",
        tableSlips.SWAPPED: "The difference fits two swapped digits" + (" in the printed total." if first and places[0]["cell"] == item["cell"] else f" in {first}."),
    }[item["cause"]]
    others = sorted(set(item["repeated"]) - {item["cell"]})
    return words + (f" The same difference is in {' and '.join(others)}." if others else "")


def table_slip(item, file):
    parts = [part for part in item["parts"] if part["amount"]]
    expected, printed, gap = (pesos(item[name]) for name in ("expected", "amount", "gap"))
    rows = [("", part["label"] or part["cell"], pesos(part["amount"]) * part["sign"], part["cell"]) for part in parts]
    if len(parts) > MOST_LINES:
        rows = [("", f"Sum of {len(parts)} Lines", expected, f"{parts[0]['cell']} to {parts[-1]['cell']}")]
    rows += [("total", "Should Be", expected, ""), ("total", "Printed", printed, item["cell"]), ("gap", "Difference", gap, "")]
    name = line_name(item["label"]) if len(item["label"]) > SHORTEST_NAME else f"Total in {item['cell']}"
    return dict(group=ADD_UP, name=name, gap=gap, place=item["sheet"].strip(), rows=rows, words=slip_words(item), files=[file], reviewed=FOUND)


def table_slips(workbooks, shown):
    found = []
    for workbook in workbooks:
        shown = shown | {(broken["failed"][0]["total"]["sheet"].strip(), broken["failed"][0]["total"]["cell"]) for broken in workbook.get("broken", ())}
        for item in workbook.get("slips", ()):
            cells = {(item["sheet"].strip(), cell) for cell in (item["cell"], *item["repeated"])}
            if item["cause"] in tableSlips.PROVEN and abs(pesos(item["gap"])) >= SMALLEST_SLIP and not cells & shown:
                found.append(table_slip(item, workbook["file"]))
    return found


def findings(record, workbooks):
    if record["province"] != PROVINCE:
        return []
    amounts, found = printed_amounts(workbooks), []
    byHand = {(item["sheet"].strip(), item.get("cell")) for item in read(SLIPS) if (item["town"], item["year"]) == (record["town"], record["year"])}
    found += table_slips(workbooks, byHand)
    for item in read(SLIPS):
        if (item["town"], item["year"]) != (record["town"], record["year"]):
            continue
        shown = item.get("printed") or next(amount for _, amount, cell in item["parts"] if cell == item.get("cell", ""))
        file = amounts.get((item["sheet"], item.get("cell"), abs(money(shown))))
        if file or "cell" not in item:
            found.append(slip(item, file or (SUMMARIES / item["file"]).as_posix()))
    for item in read(GAPS):
        if (item["town"], item["reportYear"]) != (record["town"], record["year"]) or abs(item["gap"]) < SMALLEST:
            continue
        sheet, _, cell = item["workbookPlace"].rpartition(" ")
        if file := amounts.get((sheet.strip(), cell, abs(money(item["workbook"])))):
            found.append(summary_gap(item, file))
    order = (QUESTION, ADD_UP, AGAINST)
    return sorted(found, key=lambda part: (order.index(part["group"]), -abs(part["gap"])))
