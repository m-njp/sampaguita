import base64
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from math import log
from pathlib import Path
from threading import RLock

from sampaguita.core.policy import load_policy
from sampaguita.core.shared import ARCHIVE, CACHE, DATA, RESULTS, display, number, read, sha
from sampaguita.pdfReview.narrativeSearch import clean

PANEL = RESULTS / "regionOnePanel"
PANEL_YEAR = 2024
STATEMENTS = "fs_workbook"
SUMMARY = "executive_summary"
MOST_ROWS = 80
MOST_CELLS = 60
MOST_HITS = 10
MOST_FINDINGS = 6
MOST_LISTED = 12
PASSAGE_WORDS = 70
PASSAGE_STEP = 35
CLOSEST_PAGES = 40
AMOUNT_WEIGHT = 4
LONGEST_LABEL = 90
CELL = re.compile(r"(?P<sign>-?)(?:(?P<sheet>.+)!)?\$?(?P<column>[A-Z]{1,3})\$?(?P<row>\d{1,5})(?::\$?(?P<lastColumn>[A-Z]{1,3})\$?(?P<lastRow>\d{1,5}))?")
WORD = re.compile(r"\d[\d,]*(?:\.\d+)?|[^\W\d_]{3,}")
TOO_COMMON = frozenset("the and for was were are that this with from its not has have been which their amount year".split())


class ToolProblem(Exception):
    pass


@dataclass(frozen=True)
class ToolResult:
    text: str
    image: str = ""


@dataclass(frozen=True)
class Source:
    province: str
    town: str
    year: int
    kind: str
    path: Path
    sha256: str


def shown(amount):
    return f"{amount:,.2f}"


def short(text):
    line = " ".join(str(text or "").split())
    return line if len(line) <= LONGEST_LABEL else line[: LONGEST_LABEL - 3] + "..."


@lru_cache(maxsize=1)
def known_sources():
    found = []
    documents, workbooks = DATA / "finances/documents.csv", DATA / "financial-statements/index.csv"
    for row in read(documents) if documents.exists() else []:
        found.append(Source("Cagayan", row["town"], int(row["fiscal_year"]), row["kind"], DATA / row["file"], row["sha256"]))
    for row in read(workbooks) if workbooks.exists() else []:
        found.append(Source("Cagayan", row["municipality"], int(row["report_year"]), row["kind"], DATA / row["file"], row["sha256"]))
    inventory = PANEL / "inventory.json"
    for row in json.loads(inventory.read_text(encoding="utf8")) if inventory.exists() else []:
        for name, kind in (("book", STATEMENTS), ("summary", SUMMARY)):
            if name in row:
                found.append(Source(row["province"], row["town"], PANEL_YEAR, kind, PANEL / row[name], row[f"{name}_sha"]))
    return tuple(found)


@lru_cache(maxsize=1)
def saved_pages():
    path = CACHE / "pages.jsonl"
    recorded = {row["path"]: row["sha256"] for row in read(ARCHIVE / "cache.csv")}
    if not path.exists() or sha(path) != recorded[path.as_posix()]:
        return {}
    pages = defaultdict(dict)
    with path.open(encoding="utf8") as stream:
        for line in stream:
            page = json.loads(line)
            pages[page["sha256"]][page["page"]] = clean(page["text"])
    return dict(pages)


def saved_record(path):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else None


def words_of(text):
    found = (word.casefold().replace(",", "") for word in WORD.findall(text))
    return [word for word in found if word not in TOO_COMMON]


def passages(text):
    words = text.split()
    for start in range(0, max(len(words) - PASSAGE_STEP, 1), PASSAGE_STEP):
        yield " ".join(words[start : start + PASSAGE_WORDS])


class AuditTools:
    Problem = ToolProblem

    def __init__(self, workbooks=(), home=None, opened=None):
        self.sources = {}
        for source in (*known_sources(), *workbooks):
            self.sources[source.province, source.town, source.year, source.kind] = source
        self.home = home
        self.lock = RLock()
        self.kept = {}
        for source, (sheets, raw) in (opened or {}).items():
            self.kept["book", source] = {sheet["sheet"]: (sheet, raw.get(sheet["sheet"], {})) for sheet in sheets}

    def keep(self, name, make):
        with self.lock:
            if name not in self.kept:
                self.kept[name] = make()
            return self.kept[name]

    def place(self, town, province=""):
        from sampaguita.clues.newWorkbook import key_of

        name, _, written = str(town).partition(",")
        wanted, where = key_of(name), key_of(str(province) or written)
        places = {(source.province, source.town) for source in self.sources.values() if wanted and key_of(source.town) == wanted}
        places = {place for place in places if not where or key_of(place[0]) == where}
        if not places:
            raise ToolProblem("No report of that town is on this computer.")
        if len(places) > 1:
            names = "; ".join(f"{name.strip()}, {place[0]}" for place in sorted(places))
            raise ToolProblem(f"More than one town has that name. Write one of these as the town: {names}.")
        return places.pop()

    def reports(self, province, town, year):
        mine = [source for key, source in self.sources.items() if key[:3] == (province, town, year)]
        return sorted(mine, key=lambda source: (source.kind != STATEMENTS, source.kind))

    def has_recorded_summary(self, province, town, year):
        source = self.sources.get((province, town, year, SUMMARY))
        return source is None or source in known_sources()

    def checked(self, source):
        from sampaguita.clues.newWorkbook import SEALED

        def check():
            if any(part.lower().startswith(SEALED) for part in source.path.resolve().parts):
                raise ToolProblem("This folder is sealed for the blind test.")
            if not source.path.is_file():
                raise ToolProblem("That file is recorded but is not on this computer.")
            if sha(source.path) != source.sha256:
                raise ToolProblem(f"{source.path.name} is not the recorded file, so it was not read.")
            return source.path

        return self.keep(("path", source), check)

    def book(self, source):
        from sampaguita.clues.newWorkbook import Unreadable, open_workbook

        def open_book():
            try:
                sheets, raw = open_workbook(self.checked(source))
            except Unreadable as problem:
                raise ToolProblem(str(problem)) from None
            return {sheet["sheet"]: (sheet, raw.get(sheet["sheet"], {})) for sheet in sheets}

        return self.keep(("book", source), open_book)

    def blocks(self, source):
        from sampaguita.structure.untitledStatements import settle
        from sampaguita.structure.workbookPanels import structure

        def split():
            sheets = [sheet for sheet, _ in self.book(source).values()]
            found, _ = structure(dict(book_sha=source.sha256, town=source.town, province=source.province or "Province"), sheets, source.year)
            settle(found)
            return found

        return self.keep(("blocks", source), split)

    def pages(self, source):
        def read_pages():
            self.checked(source)
            if source.sha256 in saved_pages():
                return saved_pages()[source.sha256]
            from sampaguita.readers.pageText import page_texts

            return {number: clean(text) for number, text in page_texts(source.path).items()}

        return self.keep(("pages", source), read_pages)

    def label(self, source):
        shared = len({key[0] for key in self.sources if key[1] == source.town}) > 1
        town = f"{source.town}, {source.province}" if shared else source.town
        return f"{town} {source.year}" + ("" if source.kind == STATEMENTS else f" {source.kind.removesuffix('_workbook')}")

    def sheet(self, reference):
        label, _, name = str(reference).rpartition(":")
        if label:
            books = [source for source in self.sources.values() if source.kind != SUMMARY and self.label(source).casefold() == label.strip().casefold()]
        elif self.home:
            books = [source for source in self.reports(*self.home) if source.kind != SUMMARY]
        else:
            raise ToolProblem("Name the sheet together with its report, exactly as resolve_report_context prints it.")
        for source in books:
            for sheetName, (sheet, raw) in self.book(source).items():
                if sheetName.strip().casefold() == name.strip().casefold():
                    return source, sheet, raw
        listed = [f"{self.label(source)}:{sheetName}" for source in books for sheetName in self.book(source)]
        raise ToolProblem(f"There is no such sheet. Sheets: {'; '.join(listed[:MOST_LISTED]) or 'none'}.")

    def resolve_report_context(self, town, year, province=""):
        from sampaguita.facts.figureReader import read_sheet

        place = self.place(town, province)
        mine = self.reports(*place, year)
        lines = [f"Report: {place[1]}, {place[0]}, {year}"]
        for source in mine:
            self.checked(source)
            if source.kind == SUMMARY:
                pages = self.pages(source)
                scans = [str(page) for page, text in pages.items() if not text]
                lines.append(f"Executive Summary PDF, file checked, {len(pages)} pages" + (f", scanned pages without text: {', '.join(scans)}" if scans else ""))
                continue
            lines.append(f"Workbook {source.kind}, file checked. Sheets:")
            for name, (sheet, _) in self.book(source).items():
                about, _ = read_sheet(sheet, year)
                last = sheet["rows"][-1]["row"] if sheet["rows"] else 0
                hidden = ", hidden" if about["hidden"] else ""
                lines.append(f'- "{self.label(source)}:{name}" {about["statement"]}, rows to {last}{hidden}')
        if not mine:
            lines.append("No file of this year is on this computer.")
        for other in (year - 1, year + 1):
            kinds = [source.kind for source in self.reports(*place, other) if self.checked(source)]
            lines.append(f"{other}: {', '.join(kinds) or 'nothing on this computer'}")
        return ToolResult("\n".join(lines))

    def inspect_sheet_window(self, sheet, startRow=1, endRow=MOST_ROWS):
        source, page, _ = self.sheet(sheet)
        if startRow < 1 or endRow < startRow:
            raise ToolProblem("startRow must be at least 1 and endRow must not come before it.")
        last = min(endRow, startRow + MOST_ROWS - 1)
        lines = [f"{self.label(source)}:{page['sheet']}, rows {startRow} to {last}" + (", hidden sheet" if page.get("state", "visible") != "visible" else "")]
        for row in page["rows"]:
            if startRow <= int(row["row"]) <= last:
                cells = []
                for cell in row["cells"]:
                    amount = number(cell)
                    isYear = amount is not None and re.fullmatch(r"(?:19|20)\d\d(?:\.0+)?", str(cell["value"]).strip())
                    text = short(cell.get("value")) if amount is None or isYear else shown(display(amount))
                    if text:
                        cells.append(f"{cell['address']}={text}")
                if cells:
                    lines.append(("(hidden row) " if row.get("hidden", "0") != "0" else "") + " | ".join(cells))
        if len(lines) == 1:
            lines.append("These rows are empty.")
        return ToolResult("\n".join(lines))

    def account_lines(self, source, account):
        from sampaguita.accounting.accountSolver import classify

        for block in self.blocks(source):
            if block.get("status") != "ok":
                continue
            for row in block["rows"]:
                if classify(block, row)["cls"] != account:
                    continue
                amounts = {}
                for year, amount in row["amounts"].items():
                    if len(amount["cells"]) == 1 and (value := number(amount["cells"][0])) is not None:
                        amounts[int(year)] = (display(value), amount["cells"][0]["address"])
                if amounts:
                    yield block["sheet"], row["caption"], amounts

    def inspect_account_and_deltas(self, town, year, account):
        policy = load_policy()
        place = self.place(town)
        printed, lines = defaultdict(list), [f"{account} in the reports of {place[1]}, {place[0]}"]
        for reportYear in (year - 1, year, year + 1):
            for source in self.reports(*place, reportYear):
                if source.kind != STATEMENTS:
                    continue
                for sheet, caption, amounts in self.account_lines(source, account):
                    told = [f"{fiscal}={shown(value)} ({cell})" for fiscal, (value, cell) in sorted(amounts.items(), reverse=True)]
                    fiscals = sorted(amounts)
                    change = f", change {shown(amounts[fiscals[-1]][0] - amounts[fiscals[0]][0])}" if len(fiscals) == 2 else ""
                    lines.append(f"{self.label(source)}:{sheet} \"{short(caption)}\": {', '.join(told)}{change}")
                    for fiscal, (value, _) in amounts.items():
                        printed[fiscal, reportYear].append(value)
        if len(lines) == 1:
            lines.append("No line with this account was recognized in the workbooks.")
        for fiscal in (year - 1, year):
            first, later = printed[fiscal, fiscal], printed[fiscal, fiscal + 1]
            if len(first) == len(later) == 1:
                same = "the same" if first[0] == later[0] else f"changed by {shown(later[0] - first[0])}"
                lines.append(f"{fiscal} as first reported {shown(first[0])}, as printed a year later {shown(later[0])}: {same}")
        highlight = next((name for name, label in policy.highlightClassMap.items() if label == account), None)
        for row in read(ARCHIVE / "evidence.csv") if highlight and (ARCHIVE / "evidence.csv").exists() else []:
            if (row["town"], row["line"]) == (place[1], highlight) and place[0] == "Cagayan" and abs(int(row["year"]) - year) <= 1 and self.has_recorded_summary(*place, int(row["year"])):
                told = [f"{int(row['year']) - age}={shown(Decimal(row[side]))}" for side, age in (("current", 0), ("prior", 1)) if row[side]]
                lines.append(f"Executive Summary {row['year']}, page {row['page']}: {', '.join(told) or 'not readable'}")
        return ToolResult("\n".join(lines))

    def readings(self, sheet, entry):
        from openpyxl.utils import column_index_from_string, get_column_letter

        from sampaguita.structure.cellReread import reread

        match = CELL.fullmatch(str(entry).strip())
        if not match:
            raise ToolProblem(f"{short(entry)} is not a cell. Write G1, -G2, G3:G5 or Sheet!G1.")
        source, page, raw = self.sheet(match["sheet"] or sheet)
        columns = [column_index_from_string(match[name] or match["column"]) for name in ("column", "lastColumn")]
        rows = [int(match[name] or match["row"]) for name in ("row", "lastRow")]
        size = (columns[1] - columns[0] + 1) * (rows[1] - rows[0] + 1)
        if columns[1] < columns[0] or rows[1] < rows[0] or size > MOST_CELLS:
            raise ToolProblem(f"A range may hold 1 to {MOST_CELLS} cells.")
        cells = {cell["address"]: cell for row in page["rows"] for cell in row["cells"]}
        for column in range(columns[0], columns[1] + 1):
            for row in range(rows[0], rows[1] + 1):
                address = f"{get_column_letter(column)}{row}"
                first, again = number(cells.get(address)), reread(raw.get(address))
                if first is None and again is None:
                    if size == 1:
                        raise ToolProblem(f"{address} holds no amount.")
                    continue
                if first is None or again is None or display(first) != display(again):
                    raise ToolProblem(f"Two readings of {address} do not agree, so it cannot be used.")
                yield f"{self.label(source)}:{page['sheet']}!{address}", -display(first) if match["sign"] else display(first)

    def side(self, sheet, entries):
        found = [reading for entry in entries for reading in self.readings(sheet, entry)]
        if len(found) > MOST_CELLS:
            raise ToolProblem(f"Use at most {MOST_CELLS} cells on one side.")
        return found, sum((value for _, value in found), Decimal(0))

    def compute_and_verify_cells(self, sheet, leftCells, rightCells=()):
        if not leftCells:
            raise ToolProblem("leftCells needs at least one cell.")
        lines, sums = [], []
        for name, entries in (("Left", leftCells), ("Right", rightCells)):
            if entries:
                found, total = self.side(sheet, entries)
                sums.append(total)
                lines.append(f"{name} side adds up to {shown(total)}: " + "; ".join(f"{place.rpartition(':')[2]}={shown(value)}" for place, value in found))
        if len(sums) == 2:
            gap = sums[0] - sums[1]
            holds = abs(gap) <= load_policy().tolerances["equationPesos"]
            lines.append("The two sides are equal." if holds else f"The two sides are NOT equal. Left minus right is {shown(gap)}.")
        return ToolResult("Every cell was read twice.\n" + "\n".join(lines))

    def searched(self, town, year):
        place = self.place(town) if town else None
        for source in self.sources.values():
            if source.kind != SUMMARY or (year and source.year != year) or (place and (source.province, source.town) != place):
                continue
            if place or source.sha256 in saved_pages():
                yield source

    def search_audit_passages(self, query, town="", year=0, maxHits=5):
        wanted = set(words_of(query))
        if not wanted:
            raise ToolProblem("Write at least one word or amount to look for.")
        pages = [(source, page, text, set(words_of(text))) for source in self.searched(town, year) for page, text in self.pages(source).items() if text]
        seen = Counter(word for *_, words in pages for word in wanted & words)

        def score(words):
            return sum(log(1 + len(pages) / seen[word]) * (AMOUNT_WEIGHT if word[0].isdigit() else 1) for word in wanted & words)

        closest = sorted(pages, key=lambda item: -score(item[3]))[:CLOSEST_PAGES]
        found = [(score(set(words_of(text))), source, page, text) for source, page, whole, _ in closest for text in passages(whole)]
        lines, used = [], set()
        for points, source, page, text in sorted(found, key=lambda item: -item[0]):
            if points <= 0 or len(lines) >= max(1, min(maxHits, MOST_HITS)):
                break
            if (source, page) not in used:
                used.add((source, page))
                lines.append(f'{source.town} {source.year}, Executive Summary page {page}: "{text}"')
        return ToolResult("\n".join(lines) or "No passage has any of these words. Scanned pages have no text and were not searched.")

    def live_findings(self, source):
        from sampaguita.accounting.brokenTotals import broken_totals
        from sampaguita.accounting.tableSlips import book_slips

        broken = broken_totals(self.blocks(source))
        for record in broken:
            for item in record["failed"]:
                total = item["total"]
                parts = " + ".join(f"{part['cell']} {shown(part['value'])}" for part in item["parts"][:MOST_LISTED])
                yield f"Broken total {self.label(source)}:{total['sheet']}!{total['cell']} \"{short(total['caption'])}\" {shown(total['value'])}; lines: {parts}; gap {shown(item['gap'])}"
            for group in record["candidates"][:2]:
                fixes = ", ".join(f"{reading['cell']} {shown(reading['value'])} to {shown(reading['settles'])}" + (f" ({reading['hint']})" if reading["hint"] else "") for reading in group)
                yield f"  Would add up again with: {fixes}"
        known = {(item["total"]["sheet"], item["total"]["cell"]) for record in broken for item in record["failed"]}
        for slip in book_slips([sheet for sheet, _ in self.book(source).values()]):
            if (slip["sheet"], slip["cell"]) not in known:
                amount, expected, gap = (shown(Decimal(slip[name]) / 100) for name in ("amount", "expected", "gap"))
                yield f"Table slip {self.label(source)}:{slip['sheet']}!{slip['cell']} \"{short(slip['label'])}\" {amount}, expected {expected}, gap {gap}, cause: {slip['cause']}"

    def inspect_anomalies_and_broken_totals(self, town, year):
        place = self.place(town)
        mine = self.reports(*place, year)
        lines = [f"Findings for {place[1]}, {place[0]}, {year}"]
        for source in mine:
            if source.kind == STATEMENTS:
                found = list(self.live_findings(source))
                lines += found or [f"{self.label(source)}: every total that could be checked adds up."]
        leads = saved_record(RESULTS / "whereToLook/leads.json") or []
        record = next((item for item in leads if (item["province"], item["town"], item["year"]) == (*place, year)), None)
        if record:
            lines.append(f"Compared with other reports: {record['level']}")
            for spot in record["places"][:MOST_FINDINGS]:
                clue = spot["clues"][0]
                cells = ", ".join(f"{item['sheet']}!{item['cell']} {item['year']}={shown(item['amount'])}" for item in clue["printed"][:3])
                lines.append(f"- {spot['level']}: {spot['statement']} \"{short(spot['name'])}\", {clue['kind']}, gap {shown(clue['gap'])}; {cells}")
        for gap in saved_record(RESULTS / "summaryGaps/gaps.json") or []:
            if place[0] == "Cagayan" and (gap["town"], gap["reportYear"]) == (place[1], year) and self.has_recorded_summary(*place, year):
                terms = "; ".join(f"{term['place']} \"{short(term['caption'])}\" {shown(term['amount'])}" for term in gap["terms"])
                lines.append(
                    f"Summary differs from workbook, {gap['line']} {gap['year']}: {gap['summaryPlace']} {shown(gap['summary'])}, "
                    f"{gap['workbookPlace']} {shown(gap['workbook'])}; {gap['answer']}" + (f": {terms}" if terms else "")
                )
        if not mine and len(lines) == 1:
            raise ToolProblem("No file of this year is on this computer.")
        return ToolResult("\n".join(lines))

    def inspect_pdf_page_vision(self, town, year, pageNumber):
        import pypdfium2

        place = self.place(town)
        source = next((item for item in self.reports(*place, year) if item.kind == SUMMARY), None)
        if source is None:
            raise ToolProblem("There is no Executive Summary PDF of this year on this computer.")
        with self.lock:
            document = pypdfium2.PdfDocument(self.checked(source))
            try:
                if not 1 <= pageNumber <= len(document):
                    raise ToolProblem(f"The PDF has pages 1 to {len(document)}.")
                page = document[pageNumber - 1]
                scale = load_policy().runtime["visionMode"]["imageMaxSidePx"] / max(page.get_size())
                picture = page.render(scale=scale).to_pil().convert("RGB")
            finally:
                document.close()
        stream = io.BytesIO()
        picture.save(stream, "PNG")
        text = f"Picture of page {pageNumber}, Executive Summary of {place[1]}, {place[0]}, {year}. It follows as an image."
        return ToolResult(text, "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii"))

    def call(self, name, arguments):
        specification = next((item["function"] for item in definitions() if item["function"]["name"] == name), None)
        if specification is None:
            raise ToolProblem(f"There is no tool named {short(name)}.")
        return getattr(self, name)(**checked_arguments(specification["parameters"], arguments))


def checked_arguments(parameters, arguments):
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except ValueError:
            raise ToolProblem("The arguments are not valid JSON.") from None
    if not isinstance(arguments, dict):
        raise ToolProblem("The arguments must be an object.")
    fields = parameters["properties"]
    if extra := set(arguments) - set(fields):
        raise ToolProblem(f"Unknown arguments: {', '.join(sorted(map(short, extra)))}.")
    if absent := set(parameters["required"]) - set(arguments):
        raise ToolProblem(f"Missing arguments: {', '.join(sorted(absent))}.")
    return {name: checked_value(name, fields[name], value) for name, value in arguments.items()}


def checked_value(name, field, value):
    if field["type"] == "integer":
        if isinstance(value, str) and re.fullmatch(r"\d{1,6}", value.strip()):
            value = int(value)
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ToolProblem(f"{name} must be a whole number.")
    elif field["type"] == "array":
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ToolProblem(f"{name} must be a list of cells.")
    elif not isinstance(value, str):
        raise ToolProblem(f"{name} must be text.")
    if "enum" in field and value not in field["enum"]:
        raise ToolProblem(f"{name} must be one of: {', '.join(field['enum'])}.")
    return value


def _text(description, **more):
    return dict(type="string", description=description, **more)


def _whole(description):
    return dict(type="integer", description=description)


def _tool(name, description, required, **fields):
    parameters = dict(type="object", properties=fields, required=list(required), additionalProperties=False)
    return dict(type="function", function=dict(name=name, description=description, parameters=parameters))


@lru_cache(maxsize=1)
def definitions():
    policy = load_policy()
    accounts = [name for name in policy.accounts if name != "none"] + list(policy.outsideAccounts)
    town, year = _text("Town"), _whole("Year of the report")
    sheet = _text('Sheet with its report, as resolve_report_context prints it, such as "Town 2020:Sheet"')
    cells = dict(type="array", items=dict(type="string"))
    return (
        _tool(
            "resolve_report_context", "Find a town's workbook, its sheets, its Executive Summary PDF and the years beside it. Use this first.",
            ("town", "year"), town=town, year=year, province=_text("Only needed when two towns share a name"),
        ),
        _tool(
            "inspect_sheet_window", "Read the cells of a sheet, row by row.",
            ("sheet",), sheet=sheet, startRow=_whole("First row"), endRow=_whole(f"Last row, at most {MOST_ROWS} rows at a time"),
        ),
        _tool(
            "inspect_account_and_deltas", "Show one account in the reports of the year, the year before and the year after, and whether last year's figure was changed later.",
            ("town", "year", "account"), town=town, year=year, account=_text("Account", enum=accounts),
        ),
        _tool(
            "compute_and_verify_cells", "Add and compare amounts exactly. Use this for every sum or difference; never calculate yourself.",
            ("sheet", "leftCells"), sheet=sheet,
            leftCells=cells | dict(description="Cells to add, such as G1, G2:G5, -G6 to subtract, or Other!G7"),
            rightCells=cells | dict(description="Cells of the other side, to compare"),
        ),
        _tool(
            "search_audit_passages", "Search the auditors' Executive Summaries for words or amounts.",
            ("query",), query=_text("Words or an amount"), town=_text("Only this town"), year=_whole("Only this year"), maxHits=_whole("How many passages"),
        ),
        _tool(
            "inspect_anomalies_and_broken_totals", "List totals that do not add up, unusual figures and differences between summary and workbook.",
            ("town", "year"), town=town, year=year,
        ),
        _tool(
            "inspect_pdf_page_vision", "Look at a page of the Executive Summary as a picture. Use this for scanned pages without text.",
            ("town", "year", "pageNumber"), town=town, year=year, pageNumber=_whole("Page, counted from 1"),
        ),
    )  # fmt: skip
