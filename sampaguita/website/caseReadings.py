import json
import time

from sampaguita.accounting import graphBinder
from sampaguita.clues.graphReadings import open_source
from sampaguita.core.shared import RESULTS
from sampaguita.structure.mathGraph import build_graphs, render_sheet_outline
from sampaguita.structure.workbookPanels import cagayan_books, load, structure
from sampaguita.website.replayCases import CASES

READINGS = RESULTS / "graphBinder" / "websiteReadings.json"
TRACES = RESULTS / "graphBinder" / "traces"


def statement_of(books, case):
    workbook, sheets = next(book for book in books if (book[0]["town"], int(book[0]["report_year"])) == (case.town, case.year))
    blocks, _ = structure(workbook, sheets, case.year)
    return workbook, sheets, blocks, next(block for block in blocks if block["role"] == "position")


def read_case(server, books, case):
    workbook, sheets, blocks, block = statement_of(books, case)
    graph = next(graph for graph in build_graphs(blocks, sheets) if graph.blockId == block["id"])
    harness = graphBinder.sheet_harness(server, open_source(workbook, case.year), sheets, {}, TRACES)
    start = time.perf_counter()
    binding = graphBinder.bind_sheet(graph, harness)
    seconds = time.perf_counter() - start
    checks = graphBinder.checks_of(graph, binding.rows, case.year)
    proven = {account for check in checks if check["holds"] for account in check["proves"]}
    return dict(
        seconds=round(seconds, 1),
        provenanceMode=binding.provenanceMode,
        rows={row: dict(account=account, proven=account in proven) for account, row in binding.rows.items()},
        refused=binding.refused,
        outline=render_sheet_outline(graph),
    )


def read_all(server):
    books = cagayan_books()
    readings = {case.name: read_case(server, books, case) for case in CASES}
    READINGS.write_text(json.dumps(readings, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return readings


def saved_readings():
    if not READINGS.exists():
        raise SystemExit("The model has not read the statements of the website yet. Run: python -B run.py website --read")
    return load(READINGS)
