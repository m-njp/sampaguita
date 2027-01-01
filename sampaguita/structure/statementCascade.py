"""Cascade steps 1 to 4: statement blocks, year axes, captions, sections and row levels."""

import re
from decimal import Decimal

from openpyxl.utils.cell import (
    column_index_from_string,
    coordinate_from_string,
    get_column_letter,
    range_boundaries,
)

from sampaguita.accounting.staticRollup import static_trees
from sampaguita.core.shared import number, scaled
from sampaguita.readers.statementColumns import norm
from sampaguita.readers.statementScope import LAST_YEAR, THIS_YEAR, coverage, not_actual, one_fund

HEAD_ROWS = 15
TOLERANCE = Decimal("0.05")
SMALLEST_BESIDE = 1000
WIDE = 10**6

YEAR = re.compile(
    r"(?:(?:cy|fy)\s*|dec(?:ember|\.)?\s*31\s*,?\s*|31\s+dec(?:ember|\.)?\s*,?\s*)?(20\d\d)"
    r"(?:\s*[(\[]?\s*(?:as\s+)?re-?stated\s*[)\]]?)?",
    re.I,
)
RESTATED = re.compile(r"re-?stated", re.I)
PERIOD = re.compile(
    r"(?:as\s+(?:at|of)|ended|for\s+the\s+(?:year|period))\D{0,40}?"
    r"dec(?:ember|\.)?\s*31\s*,?\s*(20\d\d)",
    re.I,
)
COMPARATIVE = re.compile(r"\b(?:comparative|corresponding)\b", re.I)
ANNOTATION = re.compile(
    r"[(\[]?\s*(?:as\s+)?re-?stated\s*[)\]]?|notes?|total|all funds|consolidated|gf|sef|tf|"
    r"f\d{3}|general fund|special education fund|trust fund|php|p|₱|amount|amounts|"
    r"\(?in (?:philippine )?pesos\)?",
    re.I,
)
CODE = re.compile(r"([1-5])[\s.\-]?\d{2}[\s.\-]?\d{2}[\s.\-]?\d{2,3}")
ELEMENT = {"1": "assets", "2": "liabilities", "3": "equity", "4": "revenue", "5": "expenses"}
SECTIONS = (
    ("assets", "current", r"current assets?"),
    ("assets", "noncurrent", r"non ?current assets?"),
    ("assets", "", r"assets"),
    ("liabilities", "current", r"current liabilit(?:y|ies)"),
    ("liabilities", "noncurrent", r"non ?current liabilit(?:y|ies)"),
    ("liabilities", "", r"liabilities"),
    ("equity", "", r"(?:net assets ?)?equity|net assets|government equity|fund balances?"),
    ("revenue", "", r"revenues?|income|revenues? and other receipts|receipts"),
    ("expenses", "", r"(?:less )?(?:current )?(?:operating )?expenses|expenditures"),
    (
        "other",
        "",
        r"add (?:deduct)?|transfers? assistance and subsid(?:y|ies)(?: from| to)?|"
        r"other non ?operating income.*|gains?|losses|financial assistance.*",
    ),
)
COMBINED = re.compile(
    r"total liabilities and (?:net assets(?: equity)?|equity|government equity|"
    r"net assets equity|fund balances?)"
)


def squash(text):
    return re.sub(r"\s+", " ", text or "").strip()


def index(cell):
    return column_index_from_string(coordinate_from_string(cell["address"])[0])


def rowof(cell):
    return coordinate_from_string(cell["address"])[1]


def visible(sheet):
    return [row for row in sheet["rows"] if row.get("hidden", "0") == "0"]


def merged(sheet):
    out = {}
    for mergedRange in sheet.get("merges") or []:
        left, _, right, _ = range_boundaries(mergedRange)
        out[mergedRange.split(":")[0]] = (left, right)
    return out


def inside(block, cell):
    return block["first"] <= index(cell) <= block["last"]


def is_caption(cell):
    value = cell.get("value") or ""
    return (
        cell["type"] in ("s", "str", "inlineStr")
        and not value.lstrip().startswith("#")
        and re.search(r"[A-Za-zñÑ]{2}", value) is not None
    )


def blocks(sheet, sheetId, split=True):
    spans = merged(sheet)
    anchors = {}
    for row in visible(sheet)[:HEAD_ROWS]:
        for cell in row["cells"]:
            text = squash(cell.get("value"))
            periodMatch = PERIOD.search(text)
            if periodMatch and not COMPARATIVE.search(text):
                left = spans.get(cell["address"], (index(cell), index(cell)))[0]
                anchors.setdefault(left, []).append(int(periodMatch[1]))
    groups = []
    for start in sorted(anchors):
        if groups and start - groups[-1][0] < 3:
            groups[-1][1].extend(anchors[start])
        else:
            groups.append((start, list(anchors[start])))
    groups = groups or [(1, [])]
    if not split:
        groups = [(1, [year for _, groupYears in groups for year in groupYears])]
    out = []
    for position, (start, years) in enumerate(groups):
        out.append(
            dict(
                id=f"{sheetId}:b{position}",
                first=1 if position == 0 else start,
                last=groups[position + 1][0] - 1 if position + 1 < len(groups) else WIDE,
                period=max(years) if years else None,
                anchors=sorted(set(years)),
            )
        )
    return out


def heading(sheet, block):
    return " ".join(
        squash(cell.get("value")).lower()
        for row in visible(sheet)[:12]
        for cell in row["cells"]
        if cell["type"] != "n" and inside(block, cell)
    )


def classify(text, tabName=""):
    normalized = norm(text)
    if re.search(r"changes in (?:net ?assets?|equity)|statement of net ?assets? equity", normalized):
        return "changes"
    if re.search(r"\bcash flows?\b", normalized):
        return "cashflow"
    if re.search(r"comparison of budget|\breconciliation\b", normalized):
        return "budget"
    if one_fund(normalized, norm(tabName)):
        return "individual fund"
    if re.search(r"\bfinancial position\b|balance sheets?\b", normalized):
        return "position"
    if re.search(r"\bfinancial performance\b|income (?:and )?expenses\b", normalized):
        return "performance"
    if re.search(r"\bnotes to (?:the )?financial statements\b", normalized):
        return "notes"
    return "other"


def header_cells(sheet, block):
    return [cell for row in visible(sheet)[:HEAD_ROWS] for cell in row["cells"] if inside(block, cell)]


def axis(sheet, block, year, reportYear, captionRows=None):
    spans = merged(sheet)
    head = header_cells(sheet, block)

    def span(cell):
        left, right = spans.get(cell["address"], (index(cell), index(cell)))
        return {columnNumber for columnNumber in range(left, right + 1) if block["first"] <= columnNumber <= block["last"]}

    dates = [(cell, int(yearMatch[1])) for cell in head if (yearMatch := YEAR.fullmatch(squash(cell.get("value"))))]
    if not dates and block["anchors"] == [reportYear]:
        dates = worded_years(head, reportYear)
    hits = [cell for cell, dateYear in dates if dateYear == year]
    if len(hits) > 1:
        group = set()
        for cell in head:
            if squash(cell.get("value")).lower() in ("all funds", "consolidated"):
                group |= span(cell)
        funds = {index(cell) for cell in head if re.fullmatch(r"F\d{3}", squash(cell.get("value")), re.I)}
        combined = [hit for hit in hits if index(hit) in group - funds]
        if len(combined) == 1 and funds:
            cell = combined[0]
            return dict(columns=span(cell), ref=cell["address"], row=rowof(cell), how="all funds")
        return dict(columns=set(), ref="", row=max(map(rowof, hits)), how="duplicate_year")
    if hits:
        cell = hits[0]
        columns = span(cell)
        printed = squash(cell.get("value"))
        if not_actual(norm(headerCell.get("value") or "") for headerCell in head if index(headerCell) in columns):
            return dict(columns=set(), ref=cell["address"], row=rowof(cell), how="column_meaning_conflict")
        if len(columns) == 1 and any(
            index(headerCell) in columns
            and re.fullmatch(
                r"f\d{3}|general fund|special education fund|trust fund", norm(headerCell.get("value") or "")
            )
            for headerCell in head
        ):
            return dict(columns=set(), ref=cell["address"], row=rowof(cell), how="fund_column_only")
        totals = [
            headerCell
            for headerCell in head
            if index(headerCell) in columns and rowof(headerCell) == rowof(cell) + 1 and norm(headerCell.get("value") or "") == "total"
        ]
        if len(totals) == 1:
            return dict(columns={index(totals[0])}, ref=cell["address"], row=rowof(cell) + 1, how="fund total")
        dateKind = "restated" if RESTATED.search(printed) else "dated"
        return dict(columns=columns, ref=cell["address"], row=rowof(cell), how=dateKind, printed=printed)
    text = heading(sheet, block)
    if (
        not dates
        and year == reportYear
        and captionRows is not None
        and re.search(r"december\s+31,?\s+" + str(year), text)
        and "comparative" not in text
    ):
        notes = notes_of(head)
        values = [
            {index(cell) for cell in row["cells"] if number(cell) is not None and inside(block, cell)} - notes
            for row, caption in captionRows
            if norm(caption).startswith("total ")
            or norm(caption) in ("current operating expenses", "surplus deficit for the period")
        ]
        values = [value for value in values if value]
        if len(values) >= 2 and len(values[0]) == 1 and all(value == values[0] for value in values):
            return dict(columns=values[0], ref="", row=None, how="single dated column")
    return dict(columns=set(), ref="", row=None, how="year_unresolved")


def worded_years(head, reportYear):
    """This Year and Last Year headings as dates; both must appear once, and the title must print the year."""
    found = [
        [cell for cell in head if pattern.fullmatch(norm(cell.get("value") or ""))] for pattern in (THIS_YEAR, LAST_YEAR)
    ]
    if any(len(cells) != 1 for cells in found):
        return []
    return [(found[0][0], reportYear), (found[1][0], reportYear - 1)]


def notes_of(head):
    return {index(cell) for cell in head if norm(cell.get("value") or "") in ("note", "notes")}


def band(sheet, block, axes):
    rows = [yearAxis["row"] for yearAxis in axes.values() if yearAxis.get("row")]
    if not rows:
        return 0
    end = max(rows)
    columns = set().union(*(yearAxis["columns"] for yearAxis in axes.values()))
    for row in visible(sheet):
        rowNumber = int(row["row"])
        if rowNumber <= end:
            continue
        cells = [cell for cell in row["cells"] if inside(block, cell)]
        if any(index(cell) in columns and number(cell) is not None for cell in cells):
            break
        texts = [squash(cell.get("value")) for cell in cells if squash(cell.get("value"))]
        if texts and all(ANNOTATION.fullmatch(text) or YEAR.fullmatch(text) for text in texts):
            end = rowNumber
            continue
        break
    return end


def caption_of(cells, leftmost, notes):
    texts = [cell for cell in cells if index(cell) < leftmost and index(cell) not in notes and is_caption(cell)]
    return max(texts, key=index) if texts else None


def beside(cells, used):
    """Amounts of a row that stand in no year column, often typed one column off. Account codes are no amounts."""
    return [
        str(amount)
        for cell in cells
        if index(cell) not in used
        and (amount := number(cell)) is not None
        and abs(amount) >= SMALLEST_BESIDE
        and not CODE.fullmatch(squash(cell.get("value")))
    ]


def records(sheet, block, axes, end, notes, local=True):
    columns = {year: yearAxis["columns"] for year, yearAxis in axes.items() if yearAxis["columns"]}
    used = set().union(*columns.values()) if columns else set()
    leftmost = min(used) if used else block["last"] + 1
    out = []
    for row in visible(sheet):
        rowNumber = int(row["row"])
        if rowNumber <= end:
            continue
        cells = [cell for cell in row["cells"] if inside(block, cell)]
        if not cells:
            continue
        caption = (
            caption_of(cells, leftmost, notes)
            if local
            else next((cell for cell in cells if is_caption(cell)), None)
        )
        amounts = {}
        for year, cols in columns.items():
            present = [cell for cell in cells if index(cell) in cols]
            found = [cell for cell in present if number(cell) is not None]
            amounts[year] = dict(
                cells=found,
                errors=[cell["address"] for cell in present if cell["type"] == "e"],
                uncached=[
                    cell["address"]
                    for cell in present
                    if "formula" in cell and not (cell.get("value") or "").strip()
                ],
            )
        code = next(
            (
                ELEMENT[codeMatch[1]]
                for cell in cells
                if index(cell) < leftmost and (codeMatch := CODE.fullmatch(squash(cell.get("value"))))
            ),
            "",
        )
        note = next(
            (squash(cell.get("value")) for cell in cells if index(cell) in notes and squash(cell.get("value"))),
            "",
        )
        out.append(
            dict(
                id=f"{block['id']}:r{rowNumber}",
                row=rowNumber,
                caption=squash(caption.get("value")) if caption else "",
                caption_cell=caption["address"] if caption else "",
                norm=norm(caption.get("value") or "") if caption else "",
                indent=(index(caption) - block["first"]) * 4 + len(caption["value"]) - len(caption["value"].lstrip())
                if caption
                else 0,
                note=note,
                code=code,
                amounts=amounts,
                beside=beside(cells, used | notes) if used else [],
            )
        )
    return out


def seed_section(sheet, block, axes, end, notes):
    if end <= 0:
        return ("", "", "")
    columns = [axis["columns"] for axis in axes.values() if axis["columns"]]
    used = set().union(*columns) if columns else set()
    leftmost = min(used) if used else block["last"] + 1
    state, sub, source = "", "", ""
    for row in visible(sheet):
        rowNumber = int(row["row"])
        if rowNumber < max(1, end - 1) or rowNumber > end:
            continue
        cells = [cell for cell in row["cells"] if inside(block, cell)]
        caption = caption_of(cells, leftmost, notes)
        if not caption:
            continue
        label = norm(caption.get("value") or "")
        if not label:
            continue
        hit = next(((section, subsection) for section, subsection, pattern in SECTIONS if re.fullmatch(pattern, label)), None)
        if hit:
            state, sub, source = hit[0], hit[1], f"{block['id']}:h{rowNumber}"
    return (state, sub, source)


def sections(rows, initial=("", "", "")):
    state, sub, source = initial
    for row in rows:
        hasAmount = any(amount["cells"] for amount in row["amounts"].values())
        hit = None
        if row["norm"] and not hasAmount:
            hit = next(
                ((section, subsection) for section, subsection, pattern in SECTIONS if re.fullmatch(pattern, row["norm"])),
                None,
            )
        if hit:
            state, sub, source = hit[0], hit[1], row["id"]
        row["section"], row["subsection"], row["section_source"] = state, sub, source
        if row["code"] and state and row["code"] != state:
            row["section_conflict"] = row["code"]
        elif row["code"] and not state:
            row["section"], row["section_source"] = row["code"], "account code"
    return rows


REF = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)(?:\s*:\s*\$?([A-Z]{1,3})\$?(\d+))?")


def terms(formula):
    cleaned = (formula or "").replace(" ", "").lstrip("=").upper()
    if not cleaned or "!" in cleaned:
        return None
    cleaned = re.sub(r"^\+", "", cleaned)
    while (sumMatch := re.fullmatch(r"SUM\((.*)\)", cleaned)) and sumMatch[1].count("(") == sumMatch[1].count(")"):
        cleaned = sumMatch[1]
    cleaned = cleaned.replace("SUM(", "(").replace(",", "+")
    out = []
    for sign, token in re.findall(r"([+\-]?)\(?([^+\-()]+)\)?", cleaned):
        sumMatch = REF.fullmatch(token)
        if not sumMatch:
            return None
        startRow, endRow = int(sumMatch[2]), int(sumMatch[4] or sumMatch[2])
        if sumMatch[3] and sumMatch[3] != sumMatch[1]:
            return None
        out.append((sign or "+", sumMatch[1], min(startRow, endRow), max(startRow, endRow)))
    return out or None


def rollups(sheet, rows, used):
    synthetic = dict(
        file=sheet.get("file", ""),
        sha256=sheet.get("sha256", ""),
        sheet=sheet.get("sheet", ""),
        town="",
        report_year=sheet.get("report_year", ""),
        rows=[
            dict(
                row=str(row["row"]),
                hidden="0",
                cells=[
                    cell
                    for amount in row["amounts"].values()
                    for cell in amount["cells"]
                    if cell["type"] == "n" and index(cell) in used
                ]
                + ([dict(address=f"A{row['row']}", type="s", value=row["caption"])] if row["caption"] else []),
            )
            for row in rows
        ],
    )
    return {
        staticTree["cell"]: [int(childAddress.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")) for childAddress in staticTree["children"]]
        for staticTree in static_trees(synthetic)
        if staticTree["status"] == "VERIFIED_ROLLUP"
    }


def levels(sheet, block, rows):
    byRow = {row["row"]: row for row in rows}
    columns = [yearAxis["columns"] for yearAxis in block["axes"].values() if yearAxis["columns"]]
    verified = rollups(sheet, rows, set().union(*columns)) if columns else {}
    for row in rows:
        row["levels"] = {}
        for year, amount in row["amounts"].items():
            if len(amount["cells"]) != 1:
                row["levels"][year] = dict(level="header" if not amount["cells"] else "ambiguous")
                continue
            cell = amount["cells"][0]
            letter = coordinate_from_string(cell["address"])[0]
            formulaTerms = terms(cell.get("formula"))
            level = dict(level="leaf")
            if formulaTerms and all(column == letter for _, column, _, _ in formulaTerms):
                children = sorted({rowNumber for _, _, startRow, endRow in formulaTerms for rowNumber in range(startRow, endRow + 1) if rowNumber in byRow})
                kind = "difference" if any(sign == "-" for sign, *_ in formulaTerms) else "total"
                level = dict(level=kind, children=children, evidence="formula")
            elif cell["address"] in verified:
                level = dict(level="total", children=verified[cell["address"]], evidence="Decimal roll-up")
            row["levels"][year] = level
        kids = {child for level in row["levels"].values() for child in level.get("children", ())}
        secs = {byRow[child]["section"] for child in kids}
        row["combined"] = bool(COMBINED.fullmatch(row["norm"])) or {"liabilities", "equity"} <= secs
    return rows


def analyse(sheet, sheetId, reportYear, *, split=True, header=True, local=True):
    if sheet.get("state", "visible") != "visible":
        return [dict(id=f"{sheetId}:b0", role="hidden", status="hidden", rows=[], axes={})]
    out = []
    for block in blocks(sheet, sheetId, split):
        block["sheet"] = sheet.get("sheet", "")
        block["heading"] = heading(sheet, block)
        block["role"] = classify(block["heading"], block["sheet"])
        block["scope"] = coverage(norm(block["heading"]), norm(block["sheet"]))
        block["scaled"] = scaled(block["heading"])
        head = header_cells(sheet, block)
        notes = notes_of(head)
        captions = [
            (row, caption["value"])
            for row in visible(sheet)
            if (caption := next((cell for cell in row["cells"] if inside(block, cell) and is_caption(cell)), None))
        ]
        block["axes"] = {
            year: axis(sheet, block, year, reportYear, captions) for year in (reportYear, reportYear - 1)
        }
        current = block["axes"][reportYear]["columns"]
        block["stale"] = bool(block["period"] and block["period"] != reportYear and not current)
        block["status"] = (
            "stale_block"
            if block["stale"]
            else "scale_unresolved"
            if block["scaled"]
            else block["axes"][reportYear]["how"]
            if not current
            else "ok"
        )
        block["band"] = band(sheet, block, block["axes"]) if header else 0
        block["notes"] = sorted(get_column_letter(noteColumn) for noteColumn in notes)
        initial = (
            seed_section(sheet, block, block["axes"], block["band"], notes) if header else ("", "", "")
        )
        block["rows"] = sections(
            records(sheet, block, block["axes"], block["band"], notes, local), initial
        )
        levels(sheet, block, block["rows"])
        out.append(block)
    return out
