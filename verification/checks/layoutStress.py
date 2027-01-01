"""Stress test on the real Region I workbooks, changed in memory only: new layouts, wrong units and planted errors.

Rules only, no classifier. A changed layout must give the same figures or a blank, a sheet in thousands or for one
fund must give blanks, and planted digit errors must be reported while the untouched workbooks stay silent.
"""

import json
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from openpyxl.utils import column_index_from_string, get_column_letter

from sampaguita.accounting import workbookPipeline
from sampaguita.accounting.brokenTotals import TOLERANCE, broken_totals
from sampaguita.core.shared import RESULTS, display, number
from sampaguita.model.faceStatementOntology import EXPANDED
from sampaguita.structure.untitledStatements import settle
from sampaguita.structure.workbookPanels import development_books, structure

OUT = RESULTS / "stressTests" / "layoutStress.json"
PARTS = 4
FAULTS_PER_WORKBOOK = 4
YEAR_HEADING = re.compile(r"(?i)\s*(?:CY |FY )?(2024|2023)(?:\.0)?(\s*\(?(?:as )?restated\)?)?\s*")
TITLE = re.compile(
    r"(?i)(?:detailed |condensed |consolidated )*(?:statements?|balance sheets?)(?: of)?(?: financial (?:position|performance))?"
)
COMPANY_WORDS = (
    (r"(?i)statements? of financial performance", "Income Statement"),
    (r"(?i)personn?el services?|personal services?", "Salaries and Wages"),
    (r"(?i)maintenance and other operating expenses", "Operating Expenses"),
    (r"(?i)net assets\s*/\s*equity|government equity", "Shareholders' Equity"),
    (r"(?i)total revenues?", "Net Sales"),
    (r"(?i)property, plant and equipment", "Fixed Assets"),
)
UNIT_TITLES = ("(in thousand pesos)", "(Amounts in '000)", "(000 omitted)")
FUND_TITLES = ("- GF", "- SEF", "- General Fund")


def split(address):
    return re.fullmatch(r"([A-Z]+)(\d+)", address).groups()


def read(workbook, sheets, raw):
    base = workbookPipeline.baseline(workbook, deepcopy(sheets), raw)
    blocks, _ = structure(workbook, sheets)
    settle(blocks)
    decided = workbookPipeline.extract(workbook, blocks, base, raw, ("alias", "pattern"), EXPANDED)
    return workbookPipeline.expanded(workbook, decided), blocks


def without_formulas(sheets):
    plain = deepcopy(sheets)
    for sheet in plain:
        for row in sheet["rows"]:
            for cell in row["cells"]:
                cell.pop("formula", None)
                cell.pop("attributes", None)
    return plain


def moved(sheets, raw, place):
    """Every cell at a new address; place takes the sheet name and the old address."""
    changed, values = deepcopy(sheets), {}
    for sheet in changed:
        name, rows = sheet["sheet"], {}
        for row in sheet["rows"]:
            for cell in row["cells"]:
                cell["address"] = place(name, cell["address"])
                rowNumber = split(cell["address"])[1]
                rows.setdefault(int(rowNumber), dict(row, row=rowNumber, cells=[]))["cells"].append(cell)
        for row in rows.values():
            row["cells"].sort(key=lambda cell: column_index_from_string(split(cell["address"])[0]))
        sheet["rows"] = [rows[rowNumber] for rowNumber in sorted(rows)]
        sheet["merges"] = [
            ":".join(place(name, corner) for corner in merged.split(":")) for merged in sheet.get("merges") or []
        ]
        values[name] = {place(name, address): value for address, value in raw.get(name, {}).items()}
    return changed, values


def reworded(sheets, raw, word, plainTabs=False, numbersToo=False):
    changed, values = deepcopy(sheets), {}
    for position, sheet in enumerate(changed, 1):
        for row in sheet["rows"]:
            for cell in row["cells"]:
                if cell["type"] != "n" or numbersToo:
                    text = word(str(cell["value"]), int(row["row"]))
                    if text != str(cell["value"]):
                        cell["value"], cell["type"] = text, "s"
        tabName = f"Sheet{position}" if plainTabs else sheet["sheet"]
        values[tabName] = raw.get(sheet["sheet"], {})
        sheet["sheet"] = tabName
    return changed, values


def year_words(current, prior):
    def word(text, rowNumber):
        found = YEAR_HEADING.fullmatch(text) if rowNumber <= 15 else None
        return text if not found else (current if found[1] == "2024" else prior) + (found[2] or "")

    return word


def untitled(text, rowNumber):
    return TITLE.sub("Report", text) if rowNumber <= 12 else text


def company_words(text, rowNumber):
    for pattern, replacement in COMPANY_WORDS:
        text = re.sub(pattern, replacement, text)
    return text


def titled(sheets, raw, note, oneFund):
    """Add a note to every statement title; for one fund also drop the words that say the sheet covers every fund."""
    noted = set()

    def note_title(sheet):
        def word(text, rowNumber):
            if rowNumber > 12:
                return text
            if oneFund:
                text = re.sub(r"(?i)consolidated|all funds", "", text)
            if re.search(r"(?i)financial (?:position|performance|condition)|balance sheet", text):
                noted.add(sheet)
                text += " " + note
            return text

        return word

    changed = []
    for sheet in sheets:
        changed += reworded([sheet], raw, note_title(sheet["sheet"]))[0]
    return changed, raw, noted


def year_columns(blocks):
    columns = {}
    for block in blocks:
        if block.get("status") == "ok" and block["role"] in ("position", "performance"):
            current, prior = (block["axes"][year]["columns"] for year in (2024, 2023))
            if len(current) == len(prior) == 1:
                columns[block["sheet"]] = (get_column_letter(*current), get_column_letter(*prior))
    return columns


def layouts(sheets, raw, columns):
    def shifted(name, address):
        letters, rowNumber = split(address)
        return get_column_letter(column_index_from_string(letters) + 3) + rowNumber

    def lowered(name, address):
        letters, rowNumber = split(address)
        return f"{letters}{int(rowNumber) + 12}"

    def exchanged(name, address):
        letters, rowNumber = split(address)
        pair = columns.get(name, ())
        return address if letters not in pair else pair[1 - pair.index(letters)] + rowNumber

    yield "values only, no formulas", (sheets, raw)
    yield "moved three columns right", moved(sheets, raw, shifted)
    yield "title block twelve rows taller", moved(sheets, raw, lowered)
    yield "prior year printed first", moved(sheets, raw, exchanged)
    yield "headings say This Year and Last Year", reworded(sheets, raw, year_words("This Year", "Last Year"), numbersToo=True)
    yield "headings say 31 December", reworded(sheets, raw, year_words("31 December 2024", "31 December 2023"), numbersToo=True)
    yield "no statement titles, plain tab names", reworded(sheets, raw, untitled, plainTabs=True)
    yield "private company wording", reworded(sheets, raw, company_words)


def printed(row, year):
    cells = row["amounts"].get(year, {}).get("cells", [])
    return cells[0] if len(cells) == 1 and number(cells[0]) else None


def groups(blocks, sheetNames):
    """Totals whose own formula lists their lines, as (sheet, total cell, line cells), for the current year."""
    found = []
    for block in blocks:
        if block.get("status") != "ok" or block.get("sheet") not in sheetNames:
            continue
        rowByNumber = {row["row"]: row for row in block["rows"]}
        for row in block["rows"]:
            level, total = row["levels"].get(2024, {}), printed(row, 2024)
            if level.get("level") != "total" or level.get("evidence") != "formula" or not total:
                continue
            lines = [printed(rowByNumber[child], 2024) for child in level["children"] if child in rowByNumber]
            lines = [line for line in lines if line]
            if lines and abs(sum(display(number(line)) for line in lines) - display(number(total))) <= TOLERANCE:
                found.append((block["sheet"], total, lines))
    return found


def digits_swapped(value, chooser):
    """The amount with two neighbouring peso digits exchanged, or None when no such change exists."""
    digits = str(abs(int(value)))
    places = [
        place
        for place in range(len(digits) - 1)
        if digits[place] != digits[place + 1] and not (place == 0 and digits[1] == "0")
    ]
    if not places:
        return None
    place = chooser.choice(places[:3])
    swapped = digits[:place] + digits[place + 1] + digits[place] + digits[place + 2 :]
    return (Decimal(swapped) + abs(value) % 1) * (1 if value > 0 else -1)


def faults(found, chooser):
    """Planted errors as (kind, {(sheet, cell): new amount})."""
    for kind in ("two digits swapped in a line", "two digits swapped in a total", "two lines exchanged in one group"):
        for _ in range(FAULTS_PER_WORKBOOK):
            sheet, total, lines = chooser.choice(found)
            if kind.startswith("two lines"):
                if len(lines) < 2:
                    continue
                first, second = chooser.sample(lines, 2)
                before = display(number(first)), display(number(second))
                if before[0] != before[1]:
                    yield kind, {(sheet, first["address"]): before[1], (sheet, second["address"]): before[0]}
                continue
            cell = total if kind.endswith("total") else chooser.choice(lines)
            changed = digits_swapped(display(number(cell)), chooser)
            if changed is not None:
                yield kind, {(sheet, cell["address"]): changed}


def every_fault(blocks, columns, workbookId):
    """Faults on the two main statements, then on equity and cash flow with a chooser of their own."""
    if found := groups(blocks, columns):
        yield from faults(found, random.Random(workbookId))
    others = {block["sheet"] for block in blocks if block["role"] in ("changes", "cashflow")} - columns.keys()
    if found := groups(blocks, others):
        yield from ((f"{kind}, equity and cash flow", changes) for kind, changes in faults(found, random.Random(workbookId)))


def planted(sheets, changes):
    changed = deepcopy(sheets)
    for sheet in changed:
        for row in sheet["rows"]:
            for cell in row["cells"]:
                if (sheet["sheet"], cell["address"]) in changes:
                    cell["value"] = str(changes[sheet["sheet"], cell["address"]])
    return changed


def run_part(part, parts, destination):
    counts = defaultdict(Counter)
    for workbook, sheets, raw in list(development_books().values())[part::parts]:
        clean, blocks = read(workbook, sheets, raw)
        expected = {slot: answer["value"] for slot, answer in clean.items() if answer.get("checked")}
        columns, plain = year_columns(blocks), without_formulas(sheets)
        for name, (changed, values) in layouts(plain, raw, columns):
            answers, _ = read(workbook, changed, values)
            for slot, value in expected.items():
                answer = answers[slot]
                outcome = "blank" if not answer.get("checked") else "right" if answer["value"] == value else "wrong"
                counts["layout: " + name][outcome] += 1
        for note in UNIT_TITLES + FUND_TITLES:
            changed, values, noted = titled(plain, raw, note, note in FUND_TITLES)
            answers, _ = read(workbook, changed, values)
            for slot in expected:
                answer = answers[slot]
                accepted = answer.get("checked") and answer["sheet"] in noted
                counts["title: " + note]["wrong" if accepted else "blank"] += 1
        for version, source in (("with formulas", sheets), ("typed only", plain)):
            before = broken_totals(structure(workbook, source)[0])
            counts["untouched workbooks, " + version].update(workbooks=1, alarms=len(before))
        for kind, changes in every_fault(blocks, columns, int(workbook["id"])):
            for version, source in (("with formulas", sheets), ("typed only", plain)):
                after = broken_totals(structure(workbook, planted(source, changes))[0])
                suspects = {
                    (record["sheet"], reading["cell"])
                    for record in after
                    for group in record["candidates"]
                    for reading in group
                }
                counts[f"planted: {kind}, {version}"].update(
                    planted=1, reported=bool(after), changed_cell_listed=bool(suspects & changes.keys())
                )
    Path(destination).write_text(json.dumps(counts), encoding="utf8")


def problems(counts):
    found = [f"{name}: {tally['wrong']} wrong figures" for name, tally in counts.items() if tally.get("wrong")]
    found += [f"{name}: {tally['alarms']} false alarms" for name, tally in counts.items() if tally.get("alarms")]
    for name, tally in counts.items():
        if "digits swapped" in name and name.endswith("with formulas") and tally["reported"] < 0.9 * tally["planted"]:
            found.append(f"{name}: only {tally['reported']} of {tally['planted']} reported")
    return found


def run():
    """Run the parts side by side, merge them, save the counts and fail when a limit is broken."""
    with tempfile.TemporaryDirectory() as folder:
        files = [Path(folder) / f"{part}.json" for part in range(PARTS)]
        running = [
            subprocess.Popen(
                [sys.executable, "-B", "run.py", "stress-test", "--part", str(part), str(PARTS), str(files[part])]
            )
            for part in range(PARTS)
        ]
        if any([process.wait() for process in running]):
            raise SystemExit("A part of the stress test stopped with an error")
        counts = defaultdict(Counter)
        for file in files:
            for name, tally in json.loads(file.read_text(encoding="utf8")).items():
                counts[name].update(tally)
    failed = problems(counts)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(dict(passed=not failed, problems=failed, counts=counts), indent=1) + "\n", encoding="utf8")
    for name, tally in counts.items():
        print(name, dict(tally))
    if failed:
        raise SystemExit("\n".join(failed))
    print("Stress test passed")
