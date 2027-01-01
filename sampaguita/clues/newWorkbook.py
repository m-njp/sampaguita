"""Workbooks Sampaguita has not seen: whose they are, what was read, what does not add up and what deserves a look.

The town and the year come from the titles inside the workbook. Every amount is read a second time by another reader and
left out when the two disagree. The reports already on this computer are only used to compare with.
"""

import hashlib
import re
import unicodedata
from collections import Counter
from pathlib import Path
from zipfile import BadZipFile, is_zipfile

from sampaguita.accounting.brokenTotals import broken_totals
from sampaguita.clues import expectedAmounts, leads
from sampaguita.clues.leadDetails import add_details
from sampaguita.clues.reportContents import Contents, figures_of
from sampaguita.core.shared import display
from sampaguita.facts import figureStore
from sampaguita.facts.figureReader import is_text, read_sheet, title_year
from sampaguita.model.statementPages import pages_of
from sampaguita.model.trainingRows import rows_of
from sampaguita.structure.cellReread import read_book, reread
from sampaguita.structure.untitledStatements import settle
from sampaguita.structure.workbookPanels import structure

SEALED = "phase4-"
OLD_EXCEL = b"\xd0\xcf\x11\xe0"
TITLE_ROWS = 10
LONGEST_TITLE = 90
LATEST_YEAR = 2099
IN_PROVINCE = r"(?:,?\s*\bprovince of\s+|,\s*)(?P<province>[^,()\d]+)"
TOWN = (
    re.compile(rf"^(?:municipality|lgu|municipal government|city(?: government)?) of (?P<town>[^,()]+?)(?:{IN_PROVINCE})?$", re.I),
    re.compile(rf"^(?P<town>[^\W\d][\w .'-]* city)(?:{IN_PROVINCE})?$", re.I),
)
PROVINCE = re.compile(r"^province of (?P<province>[^,()]+)", re.I)
BARE_PLACE = re.compile(r"^(?P<town>[^\W\d][^,()\d]{2,30}),\s*(?P<province>[^\W\d][^,()\d]{2,30})$")
MOST_SHEETS = 0.5


class Unreadable(Exception):
    """A file that cannot be analysed, with the reason in words for the person who gave it."""


def key_of(name):
    """One spelling for the same town: "STA. ANA" and "Santa Ana", "Lal-lo" and "Lal-Lo"."""
    plain = unicodedata.normalize("NFD", name.casefold())
    words = re.sub(r"[^a-z]+", " ", "".join(letter for letter in plain if not unicodedata.combining(letter))).split()
    full = {"sta": "santa", "sto": "santo"}
    return "".join(full.get(word, word) for word in words if word not in ("city", "municipality", "of"))


def titles(sheets):
    for sheet in sheets:
        for row in sheet["rows"][:TITLE_ROWS]:
            for cell in row["cells"]:
                if is_text(cell) and len(text := " ".join(cell["value"].split())) <= LONGEST_TITLE:
                    yield text


def in_use(sheets):
    """The visible sheets. Hidden ones are often left over from the town or year the file was copied from."""
    return [sheet for sheet in sheets if sheet.get("state", "visible") == "visible"] or sheets


def printed_place(sheets):
    """(town, province) as most titles print them; an empty text where none does."""
    towns, provinces = Counter(), Counter()
    sheets = in_use(sheets)
    for text in titles(sheets):
        match = next((match for pattern in TOWN if (match := pattern.match(text))), None) or PROVINCE.match(text)
        if match:
            found = match.groupdict()
            towns[(found.get("town") or "").strip()] += 1
            provinces[(found.get("province") or "").strip()] += 1
    towns.pop("", None)
    provinces.pop("", None)
    if not towns:
        bare = Counter(match.groups() for sheet in sheets for match in {BARE_PLACE.match(text) for text in titles([sheet])} if match)
        if bare and bare.most_common(1)[0][1] >= MOST_SHEETS * len(sheets):
            return bare.most_common(1)[0][0]
    return tuple(counter.most_common(1)[0][0] if counter else "" for counter in (towns, provinces))


def proper(name):
    return name.title() if name.isupper() or name.islower() else name


def settle_place(town, province, known):
    """(province, town) in the spelling of the known reports. A printed province is believed; a missing one is asked for."""
    sameName = sorted(place for place in known if key_of(place[1]) == key_of(town))
    fitting = [place for place in sameName if not province or key_of(place[0]) == key_of(province)]
    if len(fitting) == 1:
        return fitting[0]
    if len(fitting) > 1:
        places = " and ".join(place[0] for place in sameName)
        raise Unreadable(f"{sameName[0][1]} is in {places}, and this workbook does not say which one it is. Add --province and the name.")
    return proper(province), proper(town)


def printed_year(sheets):
    """The year most statements are made for, or most sheets when no statement has a title."""
    years, others = Counter(), Counter()
    for sheet in in_use(sheets):
        about, figures = read_sheet(sheet, LATEST_YEAR)
        if figures and (year := title_year(sheet, LATEST_YEAR)):
            (years if about["statement"] in leads.READABLE else others)[year] += 1
    years = years or others
    return max(years, key=lambda year: (years[year], year)) if years else None


def open_workbook(path):
    """(sheets, every cell read again by another reader)."""
    path = Path(path)
    if any(part.lower().startswith(SEALED) for part in path.resolve().parts):
        raise Unreadable("This folder is sealed for the blind test.")
    if not path.is_file():
        raise Unreadable("There is no such file.")
    with open(path, "rb") as stream:
        isOld = stream.read(4) == OLD_EXCEL
    if not isOld and not is_zipfile(path):
        raise Unreadable("This is not an Excel workbook.")
    try:
        return read_book(path)
    except ImportError:
        raise Unreadable("This is an old .xls file. Open it in Excel, save it as .xlsx and try again.") from None
    except (BadZipFile, KeyError, ValueError) as problem:
        raise Unreadable(f"The workbook could not be opened: {problem}") from None


def read_twice(figures, cells):
    """The figures another reader agrees with, and how many it does not."""
    agreed = [figure for figure in figures if (again := reread(cells.get(figure["cell"]))) is not None and str(display(again)) == figure["amount"]]
    return agreed, len(figures) - len(agreed)


def read_workbook(path, known=(), town="", province="", year=None):
    """Everything one workbook prints: its report, its figures, what became of every sheet, and its broken totals."""
    sheets, raw = open_workbook(path)
    printedTown, printedProvince = printed_place(sheets)
    if not (town or printedTown):
        raise Unreadable("No title names the town. Add --town and the name.")
    year = year or printed_year(sheets)
    if not year:
        raise Unreadable("No title prints the year. Add --year and the year.")
    province, town = settle_place(town or printedTown, province or printedProvince, known)
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    source = dict(
        book=digest[:12], file=Path(path).resolve().as_posix(), region="", province=province, town=town, report_year=year, kind="fs_workbook"
    )
    blocks, _ = structure(dict(book_sha=digest, town=town, province=province or "Province"), sheets, year)
    untitled = settle(blocks)
    figures, pages = [], []
    for position, (_, about, found) in enumerate(figureStore.workbooks((source, sheet) for sheet in sheets)):
        found, misread = read_twice(found, raw.get(about["sheet"], {}))
        isUntitled = about["statement"] not in leads.READABLE and about["sheet"] in untitled
        about |= dict(statement=untitled[about["sheet"]]) if isUntitled else {}
        pages.append({name: about[name] for name in ("sheet", "statement", "hidden", "scaled")} | dict(figures=len(found), misread=misread, untitled=isUntitled))
        if about["scaled"]:
            continue
        sheetFields = source | about | dict(sheet_id=f"{digest[:12]}:{position}", sheet_fund=about["fund"], sheet_year=about["year"])
        figures += [sheetFields | figure | dict(amount=float(figure["amount"])) for figure in found]
    lines = rows_of(dict(book_sha=digest, town=town, province=province), blocks, year)
    return dict(
        file=source["file"],
        report=(province, town, year),
        figures=figures,
        pages=pages,
        broken=[source | record for record in broken_totals(blocks)],
        lines=lines,
        statements=pages_of(blocks, lines),
    )


def known_figures():
    """Figures of the reports on this computer, or none when they were never read."""
    return figures_of() if figureStore.STORE.exists() else []


def analyse(paths, town="", province="", year=None, known=None):
    """(records for the page, the workbooks, what could not be compared). A known report of the same town and year is set aside."""
    known = known_figures() if known is None else known
    places = {(figure["province"], figure["town"]) for figure in known}
    workbooks = [read_workbook(path, places, town, province, year) for path in paths]
    reports = {workbook["report"] for workbook in workbooks}
    others = [figure for figure in known if (figure["province"], figure["town"], figure["report_year"]) not in reports]
    contents = Contents(others + [figure for workbook in workbooks for figure in workbook["figures"]])
    readable = [report for report in sorted(reports) if report in contents.reports]
    records = add_details(contents, expectedAmounts.Expected(contents.reports), leads.judge(contents, readable))
    for report in sorted(reports - set(readable)):
        records.append(dict(province=report[0], town=report[1], year=report[2], level="Can't Tell", revenue=None, read=[], places=[]))
    for record in records:
        if not others and record["level"] == "As Expected":
            record["level"] = "Can't Tell"
    return records, workbooks, missing(contents, reports, others)


def missing(contents, reports, others):
    """What could not be compared, in plain words."""
    if not others:
        return ["No other reports are on this computer, so the figures could not be compared with other towns or years."]
    out = []
    known = {place[:2] for place in contents.reports if place not in reports}
    for province, town, year in sorted(reports):
        if (province, town, year - 1) in contents.reports:
            continue
        elsewhere = sorted(place[0] for place in known if place[1] == town and place[0] != province)
        name = f"{town} in {province}" if elsewhere and province else town
        other = f" This computer has reports of {town} in {' and '.join(elsewhere)}. If that is the same town, add --province." if elsewhere else ""
        out.append(f"The {year - 1} report of {name} is not on this computer, so changes to last year's figures could not be checked.{other}")
    return out
