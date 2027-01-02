import re

from openpyxl.utils.cell import column_index_from_string, coordinate_from_string, range_boundaries

from sampaguita.accounting.staticRollup import static_trees
from sampaguita.core.policy import load_policy
from sampaguita.core.shared import number, scaled
from sampaguita.readers.statementColumns import norm
from sampaguita.readers.statementScope import LAST_YEAR, THIS_YEAR, coverage, not_actual, one_fund

HEAD_ROWS = 15
TOLERANCE = load_policy().tolerances["equationPesos"]
SMALLEST_BESIDE = 1000
WIDE = 10**6

YEAR = re.compile(
    r"(?:(?:cy|fy)\s*|dec(?:ember|\.)?\s*31\s*,?\s*|31\s+dec(?:ember|\.)?\s*,?\s*)?(20\d\d)"
    r"(?:\s*[(\[]?\s*(?:as\s+)?re-?stated\s*[)\]]?)?",
    re.I,
)
RESTATED = re.compile(r"re-?stated", re.I)
PERIOD = re.compile(r"(?:as\s+(?:at|of)|ended|for\s+the\s+(?:year|period))\D{0,40}?dec(?:ember|\.)?\s*31\s*,?\s*(20\d\d)", re.I)
COMPARATIVE = re.compile(r"\b(?:comparative|corresponding)\b", re.I)
ANNOTATION = re.compile(
    r"[(\[]?\s*(?:as\s+)?re-?stated\s*[)\]]?|notes?|total|all funds|consolidated|gf|sef|tf|"
    r"f\d{3}|general fund|special education fund|trust fund|php|p|₱|amount|amounts|"
    r"\(?in (?:philippine )?pesos\)?",
    re.I,
)
ONE_FUND_COLUMN = re.compile(r"f\d{3}|general fund|special education fund|trust fund")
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
COMBINED = re.compile(r"total liabilities and (?:net assets(?: equity)?|equity|government equity|net assets equity|fund balances?)")
REF = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)(?:\s*:\s*\$?([A-Z]{1,3})\$?(\d+))?")
STATEMENTS = (
    ("position", r"\bfinancial position\b|balance sheets?\b"),
    ("performance", r"\bfinancial performance\b|income (?:and )?expenses\b"),
    ("notes", r"\bnotes to (?:the )?financial statements\b"),
)
OTHER_STATEMENTS = (
    ("changes", r"changes in (?:net ?assets?|equity)|statement of net ?assets? equity"),
    ("cashflow", r"\bcash flows?\b"),
    ("budget", r"comparison of budget|\breconciliation\b"),
)


def squash(text):
    return re.sub(r"\s+", " ", text or "").strip()


def printed(cell):
    return squash(cell.get("value"))


def label_of(cell):
    return norm(cell.get("value") or "")


def index(cell):
    return column_index_from_string(coordinate_from_string(cell["address"])[0])


def rowof(cell):
    return coordinate_from_string(cell["address"])[1]


def visible(sheet):
    return [row for row in sheet["rows"] if row.get("hidden", "0") == "0"]


def merged(sheet):
    bounds = {mergedRange.split(":")[0]: range_boundaries(mergedRange) for mergedRange in sheet.get("merges") or []}
    return {address: (left, right) for address, (left, _, right, _) in bounds.items()}


def inside(block, row):
    return [cell for cell in row["cells"] if block["first"] <= index(cell) <= block["last"]]


def is_caption(cell):
    value = cell.get("value") or ""
    isText = cell["type"] in ("s", "str", "inlineStr") and not value.lstrip().startswith("#")
    return isText and re.search(r"[A-Za-zñÑ]{2}", value) is not None


def blocks(sheet, sheetId):
    spans, anchors = merged(sheet), {}
    for cell in [cell for row in visible(sheet)[:HEAD_ROWS] for cell in row["cells"]]:
        period = PERIOD.search(printed(cell))
        if period and not COMPARATIVE.search(printed(cell)):
            anchors.setdefault(spans.get(cell["address"], (index(cell),))[0], []).append(int(period[1]))
    groups = []
    for start in sorted(anchors):
        if groups and start - groups[-1][0] < 3:
            groups[-1][1].extend(anchors[start])
        else:
            groups.append((start, anchors[start]))
    groups = groups or [(1, [])]
    ends = [start - 1 for start, _ in groups[1:]] + [WIDE]
    return [
        dict(
            id=f"{sheetId}:b{position}",
            first=start if position else 1,
            last=end,
            period=max(years, default=None),
            anchors=sorted(set(years)),
        )
        for position, ((start, years), end) in enumerate(zip(groups, ends, strict=True))
    ]


def heading(sheet, block):
    return " ".join(printed(cell).lower() for row in visible(sheet)[:12] for cell in inside(block, row) if cell["type"] != "n")


def classify(text, tabName=""):
    normalized = norm(text)
    for role, pattern in OTHER_STATEMENTS:
        if re.search(pattern, normalized):
            return role
    if one_fund(normalized, norm(tabName)):
        return "individual fund"
    return next((role for role, pattern in STATEMENTS if re.search(pattern, normalized)), "other")


def header_cells(sheet, block):
    return [cell for row in visible(sheet)[:HEAD_ROWS] for cell in inside(block, row)]


def axis(sheet, block, year, reportYear):
    spans, head = merged(sheet), header_cells(sheet, block)

    def span(cell):
        left, right = spans.get(cell["address"], (index(cell), index(cell)))
        return set(range(max(left, block["first"]), min(right, block["last"]) + 1))

    def found(how, cell, columns=(), row=None, **more):
        return dict(columns=set(columns), ref=cell["address"], row=row or rowof(cell), how=how) | more

    dates = [(cell, int(match[1])) for cell in head if (match := YEAR.fullmatch(printed(cell)))]
    if not dates and block["anchors"] == [reportYear]:
        dates = worded_years(head, reportYear)
    hits = [cell for cell, dateYear in dates if dateYear == year]
    if len(hits) > 1:
        group = set().union(*(span(cell) for cell in head if printed(cell).lower() in ("all funds", "consolidated")))
        funds = {index(cell) for cell in head if re.fullmatch(r"F\d{3}", printed(cell), re.I)}
        combined = [hit for hit in hits if index(hit) in group - funds]
        if len(combined) == 1 and funds:
            return found("all funds", combined[0], span(combined[0]))
        return dict(columns=set(), ref="", row=max(map(rowof, hits)), how="duplicate_year")
    if hits:
        cell, columns = hits[0], span(hits[0])
        own = [other for other in head if index(other) in columns]
        if not_actual(map(label_of, own)):
            return found("column_meaning_conflict", cell)
        if len(columns) == 1 and any(ONE_FUND_COLUMN.fullmatch(label_of(other)) for other in own):
            return found("fund_column_only", cell)
        totals = [other for other in own if rowof(other) == rowof(cell) + 1 and label_of(other) == "total"]
        if len(totals) == 1:
            return found("fund total", cell, {index(totals[0])}, rowof(cell) + 1)
        return found("restated" if RESTATED.search(printed(cell)) else "dated", cell, columns, printed=printed(cell))
    columns = single_column(sheet, block, year, notes_of(head)) if not dates and year == reportYear else set()
    return dict(columns=columns, ref="", row=None, how="single dated column" if columns else "year_unresolved")


def single_column(sheet, block, year, notes):
    text = heading(sheet, block)
    if not re.search(rf"december\s+31,?\s+{year}", text) or "comparative" in text:
        return set()
    values = []
    for row in visible(sheet):
        cells = inside(block, row)
        label = next((label_of(cell) for cell in cells if is_caption(cell)), "")
        if label.startswith("total ") or label in ("current operating expenses", "surplus deficit for the period"):
            values.append({index(cell) for cell in cells if number(cell) is not None} - notes)
    values = [value for value in values if value]
    isSame = len(values) >= 2 and len(values[0]) == 1 and all(value == values[0] for value in values)
    return values[0] if isSame else set()


def worded_years(head, reportYear):
    found = [[cell for cell in head if pattern.fullmatch(label_of(cell))] for pattern in (THIS_YEAR, LAST_YEAR)]
    isPair = all(len(cells) == 1 for cells in found)
    return [(cells[0], reportYear - age) for age, cells in enumerate(found)] if isPair else []


def notes_of(head):
    return {index(cell) for cell in head if label_of(cell) in ("note", "notes")}


def amount_columns(block):
    return set().union(*(yearAxis["columns"] for yearAxis in block["axes"].values()))


def leftmost(block):
    return min(amount_columns(block), default=block["last"] + 1)


def band(sheet, block):
    end = max((yearAxis["row"] for yearAxis in block["axes"].values() if yearAxis["row"]), default=0)
    columns = amount_columns(block)
    for row in visible(sheet) if end else []:
        if int(row["row"]) <= end:
            continue
        cells = inside(block, row)
        texts = [printed(cell) for cell in cells if printed(cell)]
        hasAmount = any(index(cell) in columns and number(cell) is not None for cell in cells)
        if hasAmount or not texts or not all(ANNOTATION.fullmatch(text) or YEAR.fullmatch(text) for text in texts):
            break
        end = int(row["row"])
    return end


def caption_of(cells, limit, notes):
    return max((cell for cell in cells if index(cell) < limit and index(cell) not in notes and is_caption(cell)), key=index, default=None)


def beside(cells, used):
    return [
        str(amount)
        for cell in cells
        if index(cell) not in used
        and (amount := number(cell)) is not None
        and abs(amount) >= SMALLEST_BESIDE
        and not CODE.fullmatch(printed(cell))
    ]


def amounts_in(cells, columns):
    present = [cell for cell in cells if index(cell) in columns]
    return dict(
        cells=[cell for cell in present if number(cell) is not None],
        errors=[cell["address"] for cell in present if cell["type"] == "e"],
        uncached=[cell["address"] for cell in present if "formula" in cell and not (cell.get("value") or "").strip()],
    )


def records(sheet, block, notes):
    used, limit, out = amount_columns(block), leftmost(block), []
    for row in visible(sheet):
        rowNumber, cells = int(row["row"]), inside(block, row)
        if rowNumber <= block["band"] or not cells:
            continue
        caption = caption_of(cells, limit, notes) or dict(address="", value="")
        text = caption["value"]
        codes = [match[1] for cell in cells if index(cell) < limit and (match := CODE.fullmatch(printed(cell)))]
        out.append(
            dict(
                id=f"{block['id']}:r{rowNumber}",
                row=rowNumber,
                caption=squash(text),
                caption_cell=caption["address"],
                norm=norm(text),
                indent=(index(caption) - block["first"]) * 4 + len(text) - len(text.lstrip()) if text else 0,
                code=ELEMENT[codes[0]] if codes else "",
                amounts={year: amounts_in(cells, yearAxis["columns"]) for year, yearAxis in block["axes"].items() if yearAxis["columns"]},
                beside=beside(cells, used | notes) if used else [],
            )
        )
    return out


def section_of(label):
    return next(((section, subsection) for section, subsection, pattern in SECTIONS if re.fullmatch(pattern, label)), None)


def seed_section(sheet, block, notes):
    end, state = block["band"], ("", "")
    for row in visible(sheet) if end else []:
        if max(1, end - 1) <= int(row["row"]) <= end:
            caption = caption_of(inside(block, row), leftmost(block), notes)
            state = (caption and section_of(label_of(caption))) or state
    return state


def sections(rows, state):
    for row in rows:
        hasAmount = any(amount["cells"] for amount in row["amounts"].values())
        state = (not hasAmount and section_of(row["norm"])) or state
        row["section"], row["subsection"] = state if state[0] else (row["code"], "")
    return rows


def terms(formula):
    cleaned = (formula or "").replace(" ", "").lstrip("=").upper()
    if not cleaned or "!" in cleaned:
        return None
    cleaned = re.sub(r"^\+", "", cleaned)
    while (sumMatch := re.fullmatch(r"SUM\((.*)\)", cleaned)) and sumMatch[1].count("(") == sumMatch[1].count(")"):
        cleaned = sumMatch[1]
    out = []
    for sign, token in re.findall(r"([+\-]?)\(?([^+\-()]+)\)?", cleaned.replace("SUM(", "(").replace(",", "+")):
        reference = REF.fullmatch(token)
        if not reference or reference[3] not in (None, reference[1]):
            return None
        ends = sorted((int(reference[2]), int(reference[4] or reference[2])))
        out.append((sign or "+", reference[1], *ends))
    return out or None


def rollups(sheet, rows, used):
    def numbers_of(row):
        return [cell for amount in row["amounts"].values() for cell in amount["cells"] if cell["type"] == "n" and index(cell) in used]

    def named(row):
        return [dict(address=f"A{row['row']}", type="s", value=row["caption"])] if row["caption"] else []

    about = {name: sheet.get(name, "") for name in ("file", "sha256", "sheet", "report_year")} | dict(town="")
    plain = [dict(row=str(row["row"]), hidden="0", cells=numbers_of(row) + named(row)) for row in rows]
    return {
        tree["cell"]: [coordinate_from_string(child)[1] for child in tree["children"]]
        for tree in static_trees(about | dict(rows=plain))
        if tree["status"] == "VERIFIED_ROLLUP"
    }


def level_of(amount, byRow, verified):
    if len(amount["cells"]) != 1:
        return dict(level="ambiguous" if amount["cells"] else "header")
    cell = amount["cells"][0]
    letter, found = coordinate_from_string(cell["address"])[0], terms(cell.get("formula"))
    if found and all(column == letter for _, column, _, _ in found):
        children = sorted({row for _, _, start, end in found for row in range(start, end + 1) if row in byRow})
        return dict(level="difference" if any(sign == "-" for sign, *_ in found) else "total", children=children, evidence="formula")
    if cell["address"] in verified:
        return dict(level="total", children=verified[cell["address"]], evidence="Decimal roll-up")
    return dict(level="leaf")


def levels(sheet, block):
    rows, used = block["rows"], amount_columns(block)
    byRow = {row["row"]: row for row in rows}
    verified = rollups(sheet, rows, used) if used else {}
    for row in rows:
        row["levels"] = {year: level_of(amount, byRow, verified) for year, amount in row["amounts"].items()}
        children = {child for level in row["levels"].values() for child in level.get("children", ())}
        row["combined"] = bool(COMBINED.fullmatch(row["norm"])) or {"liabilities", "equity"} <= {byRow[child]["section"] for child in children}


def status_of(block, reportYear):
    current = block["axes"][reportYear]
    if block["period"] not in (None, reportYear) and not current["columns"]:
        return "stale_block"
    if scaled(block["heading"]):
        return "scale_unresolved"
    return "ok" if current["columns"] else current["how"]


def analyse(sheet, sheetId, reportYear):
    if sheet.get("state", "visible") != "visible":
        return [dict(id=f"{sheetId}:b0", role="hidden", status="hidden", rows=[], axes={})]
    out, name = blocks(sheet, sheetId), sheet.get("sheet", "")
    for block in out:
        words, notes = heading(sheet, block), notes_of(header_cells(sheet, block))
        block |= dict(sheet=name, heading=words, role=classify(words, name), scope=coverage(norm(words), norm(name)))
        block["axes"] = {year: axis(sheet, block, year, reportYear) for year in (reportYear, reportYear - 1)}
        block["status"] = status_of(block, reportYear)
        block["band"] = band(sheet, block)
        block["rows"] = sections(records(sheet, block, notes), seed_section(sheet, block, notes))
        levels(sheet, block)
    return out
