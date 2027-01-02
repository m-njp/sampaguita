import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from pathlib import Path

from sampaguita.accounting import equationTerms, graphBinder
from sampaguita.core.shared import RESULTS
from sampaguita.facts import figureStore
from sampaguita.model.auditTools import Source
from sampaguita.model.trainingRows import rows_of
from sampaguita.structure.mathGraph import MAIN, build_graphs
from sampaguita.structure.workbookPanels import pool_books, structure

FOLDER = RESULTS / "whereToLook"
OUT = FOLDER / "likelyMeanings.json"
CODE = (
    *(Path("sampaguita") / name for name in ("accounting/equationTerms.py", "accounting/graphBinder.py", "structure/mathGraph.py", "core/auditHarness.py")),
    Path("reference/auditPolicy.json"),
)


def suggestion(row, label):
    return dict(book=row["book"][:12], sheet=row["sheet"].strip(), row=row["row"], caption=" ".join(row["caption"].split()), label=label)


def readings_path():
    digest = hashlib.sha256(b"".join(path.read_bytes() for path in CODE)).hexdigest()[:12]
    return FOLDER / f"graphReadings.{digest}.jsonl"


def saved_readings():
    path = readings_path()
    return {record["book"]: record for record in map(json.loads, path.read_text(encoding="utf8").splitlines())} if path.exists() else {}


def open_source(workbook, year):
    return Source(workbook["province"], workbook["town"], year, "fs_workbook", Path("in-memory.xlsx"), workbook["book_sha"])


def read_book(server, workbook, sheets, year):
    blocks, _ = structure(workbook, sheets, year)
    lines = rows_of(workbook, blocks, year)
    harness = graphBinder.sheet_harness(server, open_source(workbook, year), sheets, {}, FOLDER / "traces")
    bindings = [equationTerms.read_sheet(graph, harness) for graph in build_graphs(blocks, sheets) if graph.role in MAIN]
    return dict(
        book=workbook["book_sha"],
        modes=[binding.provenanceMode for binding in bindings],
        named=[[binding.graph.sheet, row, account] for binding in bindings for account, row in binding.rows.items()],
        likely=[suggestion(line, account) for line, account in graphBinder.new_meanings(lines, bindings)],
    )


def unread_books():
    saved = saved_readings()
    return [book for book in pool_books() if book[0]["book_sha"] not in saved]


def read_known(server, most=None):
    books = unread_books()[:most]
    path = readings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(server.settings.get("questionsAtOnce", 1)) as pool:
        running = [pool.submit(read_book, server, *book) for book in books]
        try:
            for done, finished in enumerate(as_completed(running), 1):
                with path.open("a", encoding="utf8", newline="\n") as stream:
                    stream.write(json.dumps(finished.result(), ensure_ascii=False) + "\n")
                yield f"{done} of {len(books)} workbooks read"
        finally:
            pool.shutdown(cancel_futures=True)


def reports(store=figureStore.STORE):
    with closing(sqlite3.connect(store)) as database:
        sheets = database.execute("select distinct book, file, province, town, report_year from sheets")
        return {book: dict(file=file, province=province, town=town, year=int(year)) for book, file, province, town, year in sheets}


def save():
    saved = saved_readings()
    if not saved:
        return None
    places = reports()
    found = [line | places[line["book"]] for record in saved.values() for line in record["likely"] if line["book"] in places]
    OUT.write_text(json.dumps(found, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return found
