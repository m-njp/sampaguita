import inspect
import json
from pathlib import Path

from sampaguita.accounting import brokenTotals, yearContinuity
from sampaguita.core.shared import RESULTS, read
from sampaguita.structure import mathGraph
from sampaguita.structure.workbookPanels import cagayan_books, load
from sampaguita.website.caseReadings import saved_readings
from sampaguita.website.freshness import fingerprints
from sampaguita.website.pdfPage import executive_summaries, printed_line
from sampaguita.website.replayCases import CASES
from sampaguita.website.statementCase import POSITION, statement_case
from sampaguita.website.townFigures import town_years, web_name
from verification.checks.regionTwoScore import BLANK, BOTH, OTHER, SAME, WITH_TRANSFERS
from verification.checks.regionTwoScore import OUT as REGION_TWO

OUTPUT = Path("website/src/data")
STRESS = RESULTS / "stressTests" / "layoutStress.json"
WORDING = RESULTS / "graphBinder" / "benchmark.json"
ZIP_CODES = Path("reference/cagayanZipCodes.csv")


def _read_share(count):
    return dict(part=count.get("right", 0), whole=count.get("right", 0) + count.get("blank", 0) + count.get("wrong", 0))


def performance(readings):
    counts = load(STRESS)["counts"]
    inLine, inTotal = (counts[f"planted: two digits swapped in a {place}, typed only"] for place in ("line", "total"))
    clean = counts["untouched workbooks, typed only"]
    exchanged = counts["planted: two lines exchanged in one group, with formulas"]
    wording = load(WORDING)["wording"]
    if wording["measured"] != wording["prepared"]:
        raise SystemExit("Not every reworded line is measured yet. Run: python -B run.py graph-benchmark --part wording")
    return dict(
        swappedInLine=dict(part=inLine["reported"], whole=inLine["planted"]),
        swappedInTotal=dict(part=inTotal["reported"], whole=inTotal["planted"]),
        falseAlarms=dict(part=clean["alarms"], whole=clean["workbooks"]),
        exchanged=dict(part=exchanged["reported"], whole=exchanged["planted"]),
        reworded=dict(part=wording["accounts"]["right"], whole=sum(wording["accounts"].values())),
        movedColumns=_read_share(counts["layout: moved three columns right"]),
        companyWording=_read_share(counts["layout: private company wording"]),
        inThousands=_read_share(counts["title: (in thousand pesos)"]),
        secondsPerStatement=round(sum(reading["seconds"] for reading in readings.values()) / len(readings)),
        **regions(),
    )


def regions():
    first, second = load(WORDING)["region"], load(REGION_TWO)
    figures, outcomes = first["expanded"], second["outcomes"]
    totals = dict(same=(SAME, WITH_TRANSFERS), different=(BOTH, OTHER), blank=(BLANK,))
    return dict(
        regionOne=dict(workbooks=first["workbooks"], wrong=figures["wrong"], right=dict(part=figures["right"] + figures["right_blanks"], whole=figures["asked"])),
        regionTwo=dict(workbooks=second["workbooks"]) | {name: dict(part=sum(outcomes.get(outcome, 0) for outcome in kinds), whole=second["figures"]) for name, kinds in totals.items()},
    )


def coverage(books, cases):
    zipCodes = {row["town"]: row["zip_code"] for row in read(ZIP_CODES)}
    reports = {(document["town"], int(document["fiscal_year"])): document["source_url"] for document in executive_summaries()}
    confirmed = {
        (case["town"], case["year"]): {account: figure["value"] for account, figure in zip(POSITION, case["pdf"]["figures"], strict=True)}
        for case in cases
    }
    figures = town_years(reports, confirmed)
    names = sorted({workbook["town"] for workbook, _ in books})
    if missing := set(names) ^ set(zipCodes) | set(names) ^ set(figures):
        raise SystemExit(f"These towns lack a workbook, a ZIP code or figures: {sorted(missing)}")
    towns = [
        dict(name=town, page=f"{web_name(town)}-cagayan", zip=zipCodes[town], report=figures[town][-1]["report"], reportYear=figures[town][-1]["year"])
        for town in names
    ]
    return dict(statements=len(books), towns=towns), {town: figures[town] for town in names}


def code_excerpts():
    functions = dict(read=printed_line, classify=mathGraph.render_sheet_outline, verify=brokenTotals.equation, compare=yearContinuity.compare)
    excerpts = {}
    for name, function in functions.items():
        path = Path(inspect.getsourcefile(function)).resolve().relative_to(Path.cwd())
        excerpts[name] = dict(path=path.as_posix(), code=inspect.getsource(function).rstrip())
    return excerpts


def write_all():
    (OUTPUT / "cases").mkdir(parents=True, exist_ok=True)
    books, readings = cagayan_books(), saved_readings()
    cases = {case.name: statement_case(books, case, readings[case.name]) for case in CASES}
    covered, figures = coverage(books, cases.values())
    contents = {
        "performance": performance(readings),
        "coverage": covered,
        "townYears": figures,
        **{f"cases/{name}": case for name, case in cases.items()},
        "codeExcerpts": code_excerpts(),
        "sources": fingerprints(),
    }
    for name, content in contents.items():
        text = json.dumps(content, ensure_ascii=False, indent=1) + "\n"
        (OUTPUT / f"{name}.json").write_text(text, encoding="utf8", newline="\n")
    return contents
