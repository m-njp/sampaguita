"""All figures of all workbooks in one local database, rebuilt from the sources at any time."""

import json
import sqlite3
from itertools import groupby
from pathlib import Path

from sampaguita.core.shared import CACHE, tabs
from sampaguita.facts.figureReader import read_sheet

STORE = CACHE / "figures.sqlite"
SAME_AMOUNTS = 3
SAME_SIZE = 30
NOT_STATED = "not stated"
SHEET_FIELDS = "book file region province town report_year kind sheet statement fund fund_stated hidden scaled false_scale year".split()
FIGURE_FIELDS = "sheet_id row cell caption line heading element code measure fund year year_printed restated repeated aside amount".split()


def cagayan_sheets():
    for sheet in tabs():
        yield (
            dict(
                book=sheet["sha256"][:12],
                file="data/towns/" + sheet["file"],
                region="Region II",
                province="Cagayan",
                town=sheet["town"],
                report_year=int(sheet["report_year"]),
                kind=sheet["kind"],
            ),
            sheet,
        )


def region_one_sheets():
    from sampaguita.structure.workbookPanels import PANEL, development_books

    for member, sheets, _ in development_books().values():
        source = dict(
            book=member["book_sha"][:12],
            file=(PANEL / member["book"]).as_posix(),
            region="Region I",
            province=member["province"],
            town=member["town"],
            report_year=2024,
            kind="fs_workbook",
        )
        for sheet in sheets:
            yield source, sheet


def create(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    store = sqlite3.connect(path)
    store.execute(f"create table sheets (id integer primary key, {', '.join(SHEET_FIELDS)})")
    store.execute(f"create table figures ({', '.join(FIGURE_FIELDS)})")
    return store


def really_scaled(sheets):
    """Sheets headed "in thousands" whose amounts do not contradict it. Full amounts show when other sheets print
    the same ones or the largest are of the same size; shortened ones are 1000 times smaller."""
    largest = max((abs(float(figure["amount"])) for about, figures in sheets if not about["scaled"] for figure in figures), default=0)
    whole = {figure["amount"] for about, figures in sheets if not about["scaled"] for figure in figures if abs(float(figure["amount"])) >= 10_000}
    for about, figures in sheets:
        if about["scaled"]:
            amounts = {figure["amount"] for figure in figures if abs(float(figure["amount"])) >= 10_000}
            sameSize = largest and max((abs(float(figure["amount"])) for figure in figures), default=0) > largest / SAME_SIZE
            about["scaled"] = len(amounts & whole) < SAME_AMOUNTS and not sameSize
            about["false_scale"] = not about["scaled"]
    return sheets


def workbooks(sources):
    """Each workbook with its own sheets already read."""
    for _, sheets in groupby(sources, key=lambda item: item[0]["file"]):
        sheets = list(sheets)
        read = really_scaled([read_sheet(sheet, source["report_year"]) for source, sheet in sheets])
        yield from ((source, about, figures) for (source, _), (about, figures) in zip(sheets, read, strict=True))


def fill(store, sources):
    """Read every sheet and keep every figure; returns how many sheets and figures were kept."""
    counts = [0, 0]
    for source, about, figures in workbooks(sources):
        entry = dict(false_scale=False) | source | about
        if source["kind"] != "fs_workbook" and not about["fund_stated"]:
            for figure in figures:
                figure["fund"] = NOT_STATED if figure["fund"] == "all" else figure["fund"]
        sheetId = store.execute(
            f"insert into sheets ({', '.join(SHEET_FIELDS)}) values ({', '.join('?' * len(SHEET_FIELDS))})",
            [entry[name] for name in SHEET_FIELDS],
        ).lastrowid
        store.executemany(
            f"insert into figures values ({', '.join('?' * len(FIGURE_FIELDS))})",
            [[sheetId, *(figure[name] for name in FIGURE_FIELDS[1:])] for figure in figures],
        )
        counts[0] += 1
        counts[1] += len(figures)
    store.execute("create index figure_sheet on figures (sheet_id)")
    store.commit()
    return counts


def build(path=STORE):
    unfinished = path.with_suffix(".part")
    store = create(unfinished)
    counts = fill(store, (item for source in (cagayan_sheets(), region_one_sheets()) for item in source))
    store.close()
    unfinished.replace(path)
    return counts


def load(path=STORE):
    """Every figure as a plain dict joined with its sheet, without sheets whose amounts are in thousands."""
    if not Path(path).exists():
        raise SystemExit("No figures yet. Run: run.py read-figures")
    store = sqlite3.connect(path)
    names = [f"figures.{name}" for name in FIGURE_FIELDS]
    names += [f"sheets.{name} as {'sheet_' + name if name in ('fund', 'year') else name}" for name in SHEET_FIELDS]
    query = f"select {', '.join(names)} from figures join sheets on sheets.id = figures.sheet_id where not sheets.scaled"
    try:
        records = store.execute(query)
        labels = [column[0] for column in records.description]
        yield from (dict(zip(labels, record, strict=True)) for record in records)
    finally:
        store.close()


def summary(path=STORE):
    store = sqlite3.connect(path)
    rows = store.execute(
        "select statement, count(distinct sheets.id), count(*), sum(year_printed), sum(repeated) "
        "from figures join sheets on sheets.id = figures.sheet_id group by statement order by 3 desc"
    ).fetchall()
    store.close()
    return json.dumps([dict(zip(("statement", "sheets", "figures", "year_printed", "repeated"), row, strict=True)) for row in rows], indent=1)
