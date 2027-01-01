"""Totals that do not add up: which equation fails, by how much, and which printed figures could explain it.

A grouping of lines under a total is trusted only when the sheet itself proves it: by the total's own formula, or
because the same lines add up to the centavo in the other year's column. Nothing is corrected and no figure is
named as the error; every figure that would settle all the failed equations is listed.
"""

import json
import re
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
from itertools import combinations

from sampaguita.accounting import workbookPipeline
from sampaguita.accounting.accountSolver import (
    PARENTS,
    TOLERANCE,
    candidate,
    classify,
    prefer_totals,
)
from sampaguita.accounting.yearContinuity import exchanged_years
from sampaguita.core.shared import RESULTS, display, number
from sampaguita.model.faceStatementOntology import EXPANDED
from sampaguita.structure.workbookPanels import cagayan_books, development_books, structure

TOTAL_CAPTION = re.compile(r"(?:grand |sub ?)?total\b.*")
MOST_LINES = 60
MOST_CANDIDATES = 8
MOST_READINGS = 60_000
CHECKED = ("position", "performance", "changes", "cashflow")
RECORDS = RESULTS / "brokenTotals" / "records.json"


def figure(block, row, year):
    """The single printed amount of a row for a year: None when blank, False when unreadable or doubled."""
    amount = row["amounts"].get(year)
    if not amount:
        return None
    if len(amount["cells"]) > 1 or amount["errors"] or amount["uncached"]:
        return False
    if not amount["cells"]:
        return None
    cell = amount["cells"][0]
    return dict(
        sheet=block["sheet"],
        cell=cell["address"],
        row=row["row"],
        caption=row["caption"],
        value=display(number(cell)),
        exact=number(cell),
    )


def equation(name, total, parts, evidence):
    """total minus the parts; the gap is judged on exact and on displayed amounts, and the smaller one counts."""
    gap = min(
        display(total["exact"]) - display(sum(part["exact"] for part in parts)),
        total["value"] - sum(part["value"] for part in parts),
        key=abs,
    )
    return dict(name=name, total=total, parts=parts, evidence=evidence, gap=gap, holds=abs(gap) <= TOLERANCE)


def shown_as_deduction(block, item):
    """Income statements may print the total of deducted lines as a negative; the amount itself still adds up."""
    lines = sum(part["value"] for part in item["parts"])
    return block["role"] == "performance" and abs(item["total"]["value"] + lines) <= TOLERANCE


def shown_as_result(row, item):
    """A line without "total" may be a result that adds some lines, deducts some and only shows others.
    It is broken only when no such reading gives the printed amount."""
    if TOTAL_CAPTION.fullmatch(row["norm"] or ""):
        return False
    reachable = {Decimal(0)}
    for part in item["parts"]:
        if part["value"]:
            reachable |= {amount + sign * part["value"] for amount in reachable for sign in (1, -1)}
        if len(reachable) > MOST_READINGS:
            return True
    return any(abs(amount - item["total"]["value"]) <= TOLERANCE for amount in reachable)


def typed_beside(block, rows, year, item):
    """A blank line whose amount stands one column off explains the gap to the centavo. Any other amount there does not."""
    amounts = [Decimal(amount) for row in rows if figure(block, row, year) is None for amount in row["beside"]]
    return any(abs(amount - item["gap"]) <= TOLERANCE for amount in [*amounts, sum(amounts)] if amount)


def _figures(block, rows, year):
    """Printed figures of the rows, or None when any of them cannot be read."""
    found = [figure(block, row, year) for row in rows]
    if any(reading is False for reading in found):
        return None
    return [reading for reading in found if reading]


def formula_groups(block, year):
    rowByNumber = {row["row"]: row for row in block["rows"]}
    for row in block["rows"]:
        level = row["levels"].get(year, {})
        if level.get("level") != "total" or level.get("evidence") != "formula":
            continue
        total = figure(block, row, year)
        lines = [rowByNumber[child] for child in level["children"]]
        parts = _figures(block, lines, year)
        if total and parts:
            item = equation("lines add up to the total", total, parts, "formula")
            item["holds"] = item["holds"] or typed_beside(block, lines, year, item)
            yield row, item


def _adds_up(total, parts):
    """A total of zero, or a line beside its own negative, adds up by chance and proves no grouping."""
    amounts = [part["value"] for part in parts if part["value"]]
    if not total or not total["value"] or len(amounts) < 2 or any(-amount in amounts for amount in amounts):
        return False
    return equation("", total, parts, "")["holds"]


def _same_heading(row, other):
    return (row["section"], row["subsection"]) == (other["section"], other["subsection"])


def _zero_lines(block, rows, start, member, proved, firstLine):
    """Lines just above a proven group that are zero in the proving years, so may belong to it unseen.
    An opening balance stands above the first heading and has none of its own."""
    found, cursor = [], start - 1
    while cursor >= 0 and cursor not in firstLine and (_same_heading(rows[cursor], member) or not rows[cursor]["section"]):
        readings = [figure(block, rows[cursor], year) for year in proved]
        if any(reading is False or (reading and reading["value"]) for reading in readings):
            break
        found.append(cursor)
        cursor -= 1
    return found


def _years_holding(block, row, members, years):
    held = []
    for year in years:
        total, parts = figure(block, row, year), _figures(block, members, year)
        if total and parts and equation("", total, parts, "")["holds"]:
            held.append(year)
    return held


def printed_groups(block):
    """Lines under each total that add up to the centavo in a year; only a "total" caption may repeat one line.
    A line zero in the proving year is placed as suits most years: an alarm means no grouping works."""
    years = [year for year, axis in block["axes"].items() if axis["columns"]]
    rows = [row for row in block["rows"] if any(amount["cells"] for amount in row["amounts"].values())]
    firstLine, groups = {}, []
    for position, row in enumerate(rows):
        saysTotal = bool(TOTAL_CAPTION.fullmatch(row["norm"] or ""))
        members, cursor = [], position - 1
        while cursor >= 0 and len(members) < MOST_LINES:
            members.append(cursor)
            start = firstLine.get(cursor, cursor)
            lines = [rows[member] for member in members]
            proved = []
            for year in years:
                total, parts = figure(block, row, year), _figures(block, lines, year)
                if parts is None or not total:
                    continue
                if _adds_up(total, parts) or (
                    saysTotal and len(members) == 1 and parts and parts[0]["value"] == total["value"] != 0
                ):
                    proved.append(year)
            if proved:
                unseen = _zero_lines(block, rows, start, rows[cursor], proved, firstLine)
                readings = [members + unseen[:count] for count in range(len(unseen), -1, -1)]
                chosen = max(
                    readings, key=lambda reading: len(_years_holding(block, row, [rows[member] for member in reading], years))
                )
                firstLine[position] = min(start, *chosen)
                if len(chosen) > 1:
                    groups.append((row, [rows[member] for member in chosen[::-1]], proved))
                break
            cursor = start - 1
    return groups


def statement_equations(block, year):
    """A = L + E and the current plus non-current totals, only when each account has exactly one candidate row."""
    options = defaultdict(list)
    wanted = {"assets", "liabilities", "equity"} | {child for pair in PARENTS.values() for child in pair}
    for row in block["rows"]:
        account = (row.get("account") or classify(block, row, tiers=("alias", "pattern"))).get("cls")
        if account in wanted and account in EXPANDED:
            if found := candidate(block, row, account, year, "alias"):
                options[account].append(found | dict(source=row))
    prefer_totals(options)
    single = {account: found[0]["source"] for account, found in options.items() if len(found) == 1}

    def build(name, whole, parts):
        if whole not in single or any(part not in single for part in parts):
            return None
        total = figure(block, single[whole], year)
        read = _figures(block, [single[part] for part in parts], year)
        return equation(name, total, read, "statement") if total and read and len(read) == len(parts) else None

    found = [build("assets = liabilities + equity", "assets", ("liabilities", "equity"))]
    found += [build(f"{whole} = current + non-current", whole, parts) for whole, parts in PARENTS.items()]
    return [item for item in found if item]


def equations(block, year):
    """Every equation the sheet supports for one year, one per total cell and set of lines."""
    found = [item for _, item in formula_groups(block, year)]
    for row, members, proved in printed_groups(block):
        total, parts = figure(block, row, year), _figures(block, members, year)
        if total and parts:
            otherYears = ", ".join(str(provedYear) for provedYear in proved)
            item = equation("lines add up to the total", total, parts, f"same lines add up in {otherYears}")
            item["holds"] = item["holds"] or shown_as_result(row, item) or typed_beside(block, members, year, item)
            found.append(item)
    if block["role"] == "position":
        found += statement_equations(block, year)
    unique = {}
    for item in found:
        if shown_as_deduction(block, item):
            item["holds"] = True
        unique.setdefault((item["total"]["cell"], frozenset(part["cell"] for part in item["parts"])), item)
    return list(unique.values())


def _coefficient(item, cell):
    if item["total"]["cell"] == cell:
        return 1
    return -sum(part["cell"] == cell for part in item["parts"])


def _changes(cells, items):
    """The one change per cell that makes every equation hold, or None when there is none or more than one."""
    rows = [[Fraction(_coefficient(item, cell)) for cell in cells] + [-Fraction(0 if item["holds"] else item["gap"])] for item in items]
    pivots = 0
    for column in range(len(cells)):
        pivot = next((row for row in range(pivots, len(rows)) if rows[row][column]), None)
        if pivot is None:
            return None
        rows[pivots], rows[pivot] = rows[pivot], rows[pivots]
        rows[pivots] = [value / rows[pivots][column] for value in rows[pivots]]
        for row in range(len(rows)):
            if row != pivots and rows[row][column]:
                factor = rows[row][column]
                rows[row] = [value - factor * base for value, base in zip(rows[row], rows[pivots], strict=True)]
        pivots += 1
    if any(abs(row[-1]) > Fraction(TOLERANCE) for row in rows[pivots:]):
        return None
    changes = [rows[position][-1] for position in range(len(cells))]
    return [Decimal(change.numerator) / Decimal(change.denominator) for change in changes] if all(changes) else None


def hint(value, corrected):
    """An exact description of the change, or an empty string."""
    if corrected == -value:
        return "opposite sign"
    before, after = (f"{abs(amount):.2f}".replace(".", "") for amount in (value, corrected))
    if (value < 0) == (corrected < 0) and len(before) == len(after):
        differing = [position for position in range(len(before)) if before[position] != after[position]]
        if len(differing) == 2 and differing[1] == differing[0] + 1:
            if before[differing[0]] == after[differing[1]] and before[differing[1]] == after[differing[0]]:
                return "two neighbouring digits swapped"
        if len(differing) == 1:
            return "one digit different"
    return ""


def candidates(items):
    """The fewest printed figures whose change would settle every failed equation without breaking one that holds."""
    figures = {}
    for item in items:
        if not item["holds"]:
            for reading in (item["total"], *item["parts"]):
                figures.setdefault(reading["cell"], reading)
    for size in (1, 2):
        found = []
        for cells in combinations(figures, size):
            touched = [item for item in items if not item["holds"] or any(_coefficient(item, cell) for cell in cells)]
            changes = _changes(cells, touched)
            if changes:
                found.append(
                    [
                        figures[cell] | dict(settles=figures[cell]["value"] + change, hint=hint(figures[cell]["value"], figures[cell]["value"] + change))
                        for cell, change in zip(cells, changes, strict=True)
                    ]
                )
        if found:
            return sorted(found, key=lambda group: (not all(reading["hint"] for reading in group), group[0]["row"]))
    return []


def line_hint(item):
    """Whether the gap equals exactly one line: left out of the total, or counted twice in it."""
    same = [part for part in item["parts"] if part["value"] and abs(abs(part["value"]) - abs(item["gap"])) <= Decimal("0.005")]
    if len(same) != 1:
        return None
    return dict(kind="left out" if item["gap"] * same[0]["value"] < 0 else "counted twice", line=same[0])


def _linked(items):
    """Failed equations that share a figure belong to one finding."""
    groups = []
    for item in items:
        cells = {item["total"]["cell"], *(part["cell"] for part in item["parts"])}
        joined = [group for group in groups if group["cells"] & cells]
        for group in joined:
            groups.remove(group)
            cells |= group["cells"]
        groups.append(dict(cells=cells, items=[old for group in joined for old in group["items"]] + [item]))
    return [group["items"] for group in groups]


def broken_totals(blocks):
    """One record per group of linked failed equations, for each readable statement and year."""
    found = []
    for block in blocks:
        if block.get("status") != "ok" or block["role"] not in CHECKED:
            continue
        for year, axis in block["axes"].items():
            if not axis["columns"]:
                continue
            items = equations(block, year)
            holding = [item for item in items if item["holds"]]
            for failed in _linked([item for item in items if not item["holds"]]):
                possible = candidates(failed + holding)
                found.append(
                    dict(
                        sheet=block["sheet"],
                        role=block["role"],
                        year=year,
                        failed=failed,
                        candidates=possible[:MOST_CANDIDATES],
                        candidate_count=len(possible),
                        line_hint=line_hint(failed[0]) if len(failed) == 1 else None,
                    )
                )
    return found


def raw_values(sheets):
    """Cell values by sheet and address, with numbers as the workbook stores them."""
    return {
        sheet["sheet"]: {
            cell["address"]: float(cell["value"]) if cell["type"] == "n" and cell.get("value") not in (None, "") else cell.get("value")
            for row in sheet["rows"]
            for cell in row["cells"]
        }
        for sheet in sheets
    }


def accepted_amounts(workbook, sheets, blocks, reportYear):
    """Accepted figures by account and year, read by the rules alone."""
    raw = raw_values(sheets)
    base = workbookPipeline.baseline(workbook, sheets, raw, reportYear)
    decided = workbookPipeline.extract(workbook, blocks, base, raw, ("alias", "pattern"), EXPANDED, (), reportYear)
    amounts = defaultdict(dict)
    for (account, year), decision in decided.items():
        if decision.get("cell") and decision.get("checked"):
            amounts[account][year] = Decimal(decision["value"])
    return amounts


def review():
    """Check every development workbook and record what does not add up, with the cell behind each figure."""
    books = [("Cagayan", workbook, sheets) for workbook, sheets in cagayan_books()]
    books += [("Region I", workbook, sheets) for workbook, sheets, _ in development_books().values()]
    broken, exchanged, reports, checked = [], [], {}, 0
    for region, workbook, sheets in books:
        reportYear = int(workbook.get("report_year") or 2024)
        blocks, _ = structure(workbook, sheets, reportYear)
        source = dict(region=region, province=workbook["province"], town=workbook["town"], report_year=reportYear, file=workbook.get("file") or workbook["book"])
        for block in blocks:
            if block.get("status") == "ok" and block["role"] in CHECKED:
                checked += sum(len(equations(block, year)) for year, axis in block["axes"].items() if axis["columns"])
        broken.extend(source | record for record in broken_totals(blocks))
        if region == "Cagayan":
            reports[workbook["town"], reportYear] = accepted_amounts(workbook, sheets, blocks, reportYear)
    compared = 0
    for (town, year), amounts in sorted(reports.items()):
        if (town, year - 1) in reports:
            compared += 1
            if accounts := exchanged_years(reports[town, year - 1], amounts, year):
                exchanged.append(dict(town=town, year=year, accounts=accounts))
    result = dict(
        workbooks=len(books), equations_checked=checked, broken=broken, reports_compared=compared, exchanged_years=exchanged
    )
    RECORDS.parent.mkdir(parents=True, exist_ok=True)
    RECORDS.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf8", newline="\n")
    return result
