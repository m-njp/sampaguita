"""Every printed figure of a worksheet, with what its row and column say about it.

One reader for all sheets: statements, budget comparisons, obligation reports, trial balances and schedules. A column
means what the headings above it say, and new headings further down replace old ones. Nothing is guessed about an amount:
a figure whose year or fund is not printed says so.
"""

import re
from collections import Counter

from openpyxl.utils.cell import coordinate_from_string, get_column_letter, range_boundaries

from sampaguita.core.shared import display, number, scaled
from sampaguita.readers.statementColumns import norm
from sampaguita.readers.statementScope import one_fund

TITLE_ROWS = 14
STATEMENTS = (
    ("budget", r"comparison of budget|budget and actual|budgeted? amounts?\b"),
    ("obligations", r"\ballotments?\b.*\bobligations?\b|\bappropriations?\b.*\bobligations?\b|\bsa+o+b\b"),
    ("cash", r"\bcash flows?\b"),
    ("changes", r"changes in (?:net ?assets?|(?:government )?equity)|statement of (?:net ?assets? )?equity"),
    ("trial", r"\btrial balance\b"),
    ("position", r"\bfinancial (?:position|condition)\b|\bbalance sheets?\b"),
    ("performance", r"\bfinancial performance\b|\bincome and expen"),
    ("property", r"\bproperty,? plant\b"),
)
PAGES = ("position", "performance", "cash", "changes")
NOT_MONEY = ("reference", "percent")
MEASURES = (
    ("reference", r"^(?:\w+ )?dates?$|\bdate (?:of|acquired|granted|paid)\b|\b(?:check|cheque|voucher|dv|jev|or|ref(?:erence)?|property|serial) (?:no|nos|number)\b|^(?:no|qty|quantity|page)$|(?:^|\s)notes?(?: no)?$"),
    ("percent", r"\bpercent(?:age)?\b|%"),
    ("difference", r"\bdifferences?\b|\bvariances?\b|\bover under\b|\bincrease decrease\b"),
    ("balance", r"\bbalances? of\b|\bunobligated\b|\bunexpended\b|\bunallot|\bunutilized\b"),
    ("debit", r"\bdebits?\b"),
    ("credit", r"\bcredits?\b"),
    ("depreciation", r"\baccumulated (?:depreciation|impairment)\b"),
    ("carrying", r"\bnet book\b|\bcarrying\b|\bbook value\b"),
    ("opening", r"\bbeginning\b"),
    ("additions", r"\badditions?\b"),
    ("cost", r"\bcost\b"),
    ("original", r"\boriginal\b"),
    ("actual", r"\bactual\b"),
    ("final", r"\bfinal\b"),
    ("disbursed", r"\bdisburse"),
    ("obligation", r"\bobligations?\b"),
    ("allotment", r"\ballotments?\b"),
    ("appropriation", r"\bappropriations?\b|\bapprop\b"),
)
FUNDS = (
    ("all", r"\bconsolidated\b|\ball funds\b|\bcombined\b"),
    ("eliminations", r"\beliminat"),
    ("gf", r"\bgf\b|\bgen(?:eral)? fund\b|\bf ?1\d\d\b"),
    ("sef", r"\bsef\b|\bspecial education(?: fund)?\b|\bf ?2\d\d\b"),
    ("tf", r"\btf\b|\btrust funds?\b|\bf ?[34]\d\d\b"),
)
FUND_TITLES = FUNDS[2:]
ONE_FUND = ("gf", "sef", "tf")
TITLE_OF_A_FUND = re.compile(r"\bstatements?\b.*\b(?:general|special education|trust) fund$")
ELEMENTS = (
    ("assets", r"(?:total )?(?:non ?current |current )?assets?"),
    ("liabilities", r"(?:non ?current |current )?liabilit(?:y|ies)"),
    ("equity", r"(?:net assets ?)?(?:government )?equity|net assets"),
    ("revenue", r"(?:tax |local )?(?:revenues?|income|receipts)(?: and (?:other )?receipts)?|cash inflows?"),
    ("expenses", r"(?:less )?(?:current )?(?:operating )?(?:expenses|expenditures|appropriations)|cash outflows?"),
)
YEAR = re.compile(r"(?<!\d)(20[0-3]\d)(?!\d)")
CODE = re.compile(r"([1-5])[\s.\-]?(\d{2})[\s.\-]?(\d{2})[\s.\-]?(\d{2,3})")
LETTERS = re.compile(r"[A-Za-zñÑ]{2}")
ENUMERATOR = re.compile(r"^(?:(?:[a-z]|\d{1,2}|i{1,3}|iv|vi{0,3})\s+)+(?=[a-zñ]{3})")
NOTE = re.compile(r"\bnotes?(?: no)?(?: \d+(?: \d+)*)?\b")
LONGEST_HEADING = 60
TITLE = re.compile(r"^(?:consolidated |condensed |detailed )*(?:statement|status|republic|province|municipality|city|comparison|schedule)\b")
FEWEST_CODES = 5
NOTES = 0.8
DAYS = (36526, 51500)
FEWEST_DATES = 3
SECOND_COPY = 0.5
BARE_TOTALS = ("total", "totals", "sub total", "subtotal", "grand total")


def plain(text):
    """A row label without numbering, note references and typing differences that carry no meaning."""
    words = NOTE.sub(" ", norm((text or "").replace("&", " and ")))
    words = ENUMERATOR.sub("", re.sub(r"\s+", " ", words).strip())
    return re.sub(r"^(?:less|add|php|p) (?=[a-zñ]{3})", "", words).strip()


def first_match(patterns, text):
    return next((name for name, pattern in patterns if re.search(pattern, text)), "")


def fund_named(heading):
    return "gf" if heading == "general" else first_match(FUNDS, heading)


def column_of(cell):
    return coordinate_from_string(cell["address"])[0]


def is_text(cell):
    return cell["type"] in ("s", "str", "inlineStr") and bool(LETTERS.search(cell.get("value") or ""))


def printed_year(cell):
    """The year a heading cell prints, or None. An amount never counts as a year."""
    value = str(cell.get("value") or "").strip()
    if cell["type"] == "n":
        return int(float(value)) if re.fullmatch(r"20[0-3]\d(?:\.0+)?", value) else None
    if len(value) > LONGEST_HEADING:
        return None
    years = {int(year) for year in YEAR.findall(value)}
    return years.pop() if len(years) == 1 else None


def code_columns(sheet):
    """Columns of typed numbers that are nearly all account codes. A round amount can look like a code; a whole column cannot."""
    counts = {}
    for row in sheet["rows"]:
        for cell in row["cells"]:
            if cell["type"] == "n" and str(cell.get("value") or "").strip():
                count = counts.setdefault(column_of(cell), [0, 0])
                count[0] += bool(re.fullmatch(r"[1-5]\d{7}", str(cell["value"]).strip()))
                count[1] += 1
    return {column for column, (codes, numbers) in counts.items() if codes >= FEWEST_CODES and codes >= 0.9 * numbers}


def code_of(cell, codeColumns):
    match = CODE.fullmatch(str(cell.get("value") or "").strip())
    return match if match and (cell["type"] != "n" or column_of(cell) in codeColumns) else None


def is_amount(cell, codeColumns=()):
    if printed_year(cell) or code_of(cell, codeColumns):
        return False
    return number(cell) is not None


def title_of(sheet):
    return " ".join(norm(cell.get("value") or "") for row in sheet["rows"][:TITLE_ROWS] for cell in row["cells"] if is_text(cell))


def fund_of(sheet, title, tab):
    """The one fund a sheet covers, or "all". A title that ends in a fund means that fund, even when it says consolidated."""
    named = {
        first_match(FUND_TITLES, text)
        for row in sheet["rows"][:TITLE_ROWS]
        for cell in row["cells"]
        if is_text(cell) and TITLE_OF_A_FUND.search(text := norm(cell["value"]))
    }
    if len(named) == 1:
        return named.pop()
    if one_fund(title, tab):
        return first_match(FUND_TITLES, title) or first_match(FUND_TITLES, tab) or "one fund"
    return "all"


def title_year(sheet, reportYear):
    """The latest year printed in the title rows, when it is not later than the report; otherwise nothing."""
    years = [
        int(year)
        for row in sheet["rows"][:TITLE_ROWS]
        for cell in row["cells"]
        if is_text(cell)
        for year in YEAR.findall(cell["value"])
    ]
    years = [year for year in years if year <= reportYear]
    return max(years) if years else None


def spans(sheet):
    out = {}
    for mergedRange in sheet.get("merges") or []:
        left, _, right, _ = range_boundaries(mergedRange)
        out[mergedRange.split(":")[0]] = [get_column_letter(position) for position in range(left, min(right, left + 40) + 1)]
    return out


class Columns:
    """What each column holds, from the latest headings above it."""

    def __init__(self, sheet, reportYear):
        self.spans = spans(sheet)
        self.labels = min(
            (column_of(cell) for row in sheet["rows"] for cell in row["cells"] if is_text(cell)), key=lambda column: (len(column), column), default="A"
        )
        self.reportYear = reportYear
        self.meaning = {}
        self.group = {}
        self.by_fund = False

    def heading(self, row):
        """Remember the headings of a row. A row that names the General Fund and another one prints funds side by side."""
        named = {fund_named(norm(str(cell.get("value") or ""))) for cell in row["cells"] if is_text(cell)} & set(ONE_FUND)
        self.by_fund = self.by_fund or ("gf" in named and len(named) >= 2)
        for cell in row["cells"]:
            text, year = norm(str(cell.get("value") or "")), printed_year(cell)
            covered = self.spans.get(cell["address"], [column_of(cell)])
            if not text or len(text) > LONGEST_HEADING or TITLE.match(text) or (len(covered) > 1 and self.labels in covered):
                continue
            for column in covered:
                self.group.setdefault(column, []).append((text, year))

    def settle(self):
        """Apply headings read since the last figures; unmentioned columns keep their meaning. "General" alone is
        the General Fund; "Total" means the whole town only beside columns of two or more funds."""
        totals = []
        for column, entries in self.group.items():
            texts = [text for text, _ in entries]
            words = " ".join(texts)
            years = [year for _, year in entries if year]
            fund = first_match(FUNDS, words) or next(filter(None, map(fund_named, texts)), "")
            if "total" in texts and not fund:
                totals.append(column)
            found = dict(measure=first_match(MEASURES, words), fund=fund, year=years[-1] if years else None)
            found["restated"] = bool(re.search(r"\bre ?stated\b", words))
            known = self.meaning.setdefault(column, dict(measure="", fund="", year=None, restated=False))
            if found["measure"] or found["year"] or found["fund"]:
                known.update({name: value for name, value in found.items() if value})
        if self.by_fund:
            for column in totals:
                self.meaning[column]["fund"] = "all"
        self.group = {}


def read_sheet(sheet, reportYear):
    """(description of the sheet, its figures). Hidden rows are left out; a hidden sheet is read and marked."""
    title, tab = title_of(sheet), norm(sheet.get("sheet", ""))
    statement = first_match(STATEMENTS, f"{title} {tab}") or "schedule"
    fund = fund_of(sheet, title, tab)
    stated = bool(re.search(FUNDS[0][1], f"{title} {tab}"))
    about = dict(
        sheet=sheet.get("sheet", ""),
        statement=statement,
        fund=fund,
        fund_stated=stated or fund != "all",
        hidden=sheet.get("state", "visible") != "visible",
        scaled=scaled(title),
        year=title_year(sheet, reportYear),
    )
    columns = Columns(sheet, reportYear)
    codeColumns = code_columns(sheet)
    figures, heading, element = [], "", ""
    for row in sheet["rows"]:
        if row.get("hidden", "0") != "0":
            continue
        amounts = [cell for cell in row["cells"] if is_amount(cell, codeColumns)]
        texts = [cell for cell in row["cells"] if is_text(cell) and not CODE.fullmatch(cell["value"].strip())]
        codeMatch = next((match for cell in row["cells"] if (match := code_of(cell, codeColumns))), None)
        firstAmount = min((range_boundaries(cell["address"])[0] for cell in amounts), default=None)
        labels = [cell for cell in texts if firstAmount is None or range_boundaries(cell["address"])[0] < firstAmount]
        if not amounts or not labels:
            columns.heading(row)
            if labels:
                words = plain(labels[-1]["value"])
                heading = words or heading
                element = next((name for name, pattern in ELEMENTS if re.fullmatch(pattern, words)), element)
            continue
        columns.settle()
        label = labels[-1]
        for cell in amounts:
            meaning = columns.meaning.get(column_of(cell), {})
            if meaning.get("measure") in NOT_MONEY:
                continue
            value = number(cell)
            figures.append(
                dict(
                    row=int(row["row"]),
                    cell=cell["address"],
                    caption=re.sub(r"\s+", " ", label["value"]).strip(),
                    line=plain(label["value"]),
                    heading=heading,
                    element=element,
                    code="-".join(codeMatch.groups()) if codeMatch else "",
                    measure=meaning.get("measure") or "amount",
                    fund=meaning.get("fund") or fund,
                    year=meaning.get("year") or about["year"],
                    year_printed=bool(meaning.get("year")),
                    restated=bool(meaning.get("restated")),
                    amount=str(display(value)),
                )
            )
    if columns.by_fund:
        about |= dict(fund="all", fund_stated=True)
    return about, name_repeats(mark_old_years(mark_workings(drop_notes(drop_dates(figures)), about), about, reportYear))


def column(figure):
    return range_boundaries(figure["cell"])[0]


def drop_dates(figures):
    """Excel stores a date as a count of days. A column of nothing but whole day counts holds dates, not money."""
    columns = {}
    for figure in figures:
        columns.setdefault(column(figure), []).append(float(figure["amount"]))
    dates = {
        place for place, sizes in columns.items() if len(sizes) >= FEWEST_DATES and all(DAYS[0] <= size <= DAYS[1] and size == int(size) for size in sizes)
    }
    return [figure for figure in figures if column(figure) not in dates]


def drop_notes(figures):
    """The first number column holds note numbers, not money, when nearly all of them are small and whole."""
    if not figures:
        return figures
    first = min(map(column, figures))
    sizes = [abs(float(figure["amount"])) for figure in figures if column(figure) == first]
    if sum(size <= 99 and size == int(size) for size in sizes) < NOTES * len(sizes) or not any(sizes):
        return figures
    return [figure for figure in figures if column(figure) != first]


def mark_workings(figures, about):
    """Mark columns aside: another fund on a one-fund page, statement debits, or a second copy. A same-meaning
    column is a copy only if it mostly fills the same rows; else it holds parts or totals of the table."""
    if about["statement"] not in PAGES:
        return [figure | dict(aside=False) for figure in figures]
    rows, printed = {}, {}
    for figure in figures:
        column = coordinate_from_string(figure["cell"])[0]
        rows.setdefault((figure["measure"], figure["fund"], figure["year"]), {}).setdefault(column, set()).add(figure["row"])
        printed[column] = printed.get(column, False) or figure["year_printed"]
    copies = set()
    for meaning, columns in rows.items():
        filled = set()
        for column in sorted(columns, key=lambda name: (not printed[name], len(name), name)):
            if len(columns[column] & filled) > SECOND_COPY * len(columns[column]):
                copies.add((*meaning, column))
            else:
                filled |= columns[column]
    for figure in figures:
        otherFund = about["fund"] in ONE_FUND and figure["fund"] != about["fund"]
        place = figure["measure"], figure["fund"], figure["year"], coordinate_from_string(figure["cell"])[0]
        figure["aside"] = otherFund or figure["measure"] != "amount" or place in copies
    return figures


def mark_old_years(figures, about, reportYear):
    """Set aside a fund with two or more columns, none headed with the report year: headings left from last year
    cannot be trusted, and guessing this year's column would invent a difference."""
    if about["statement"] not in PAGES:
        return figures
    columns, years = {}, {}
    for figure in figures:
        if figure["measure"] == "amount" and figure["year_printed"]:
            columns.setdefault(figure["fund"], set()).add(coordinate_from_string(figure["cell"])[0])
            years.setdefault(figure["fund"], set()).add(figure["year"])
    old = {fund for fund, found in years.items() if len(columns[fund]) >= 2 and max(found) < reportYear}
    for figure in figures:
        figure["aside"] = figure["aside"] or figure["fund"] in old
    return figures


def name_repeats(figures):
    """A label repeated in one column is told apart by its heading, or marked as repeated.
    A bare "Total" is always marked."""

    def place(figure, line):
        return figure["aside"], figure["measure"], figure["fund"], figure["year"], line

    seen = Counter(place(figure, figure["line"]) for figure in figures)
    for figure in figures:
        if seen[place(figure, figure["line"])] > 1 and figure["heading"]:
            figure["line"] = f"{figure['heading']} > {figure['line']}"
    seen = Counter(place(figure, figure["line"]) for figure in figures)
    for figure in figures:
        figure["repeated"] = seen[place(figure, figure["line"])] > 1 or figure["line"].split(" > ")[-1] in BARE_TOTALS
    return figures
