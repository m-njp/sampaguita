import argparse
import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

AT_ONCE = 2


def read_figures(arguments):
    from sampaguita.facts import figureStore

    sheets, figures = figureStore.build()
    print(json.dumps(dict(sheets=sheets, figures=figures, saved=figureStore.STORE.as_posix()), indent=1))


def summary_gaps(arguments):
    from sampaguita.accounting import summaryGaps

    argparse.ArgumentParser(prog="run.py summary-gaps", description="Search the workbook for what an Executive Summary added or left out, and test the search against luck.").parse_args(arguments)
    summaryGaps.run()


def statement_checks(arguments):
    from sampaguita.accounting import statementChecks

    argparse.ArgumentParser(
        prog="run.py statement-checks", description="Check equity, net surplus with transfers, obligation balances and obligations against appropriations."
    ).parse_args(arguments)
    statementChecks.run()


def analyse(arguments):
    from sampaguita.clues import newWorkbook
    from sampaguita.reports.builders import newWorkbookPage, tracedFindings

    parser = argparse.ArgumentParser(prog="run.py analyse", description="Read workbooks Sampaguita has not seen and write a report of where to look.")
    parser.add_argument("files", nargs="+", metavar="FILE", help="Excel workbook with financial statements")
    parser.add_argument("--town", default="", help="the town, when the titles do not name it")
    parser.add_argument("--province", default="", help="the province, when the town is not clear without it")
    parser.add_argument("--year", type=int, help="the year of the report, when the titles do not print it")
    parser.add_argument("--each", action="store_true", help="write one report for each town and year; FILE can also be a folder")
    add_engine(parser)
    options = parser.parse_args(arguments)

    def say(record, mine):
        proven, traced = sum(len(workbook["broken"]) for workbook in mine), len(tracedFindings.findings(record, mine))
        print(f"{record['town']} {record['year']}: {record['level']}, {len(record['places'])} to look at, {proven} totals that do not add up, differences traced: {traced}")

    if options.each:
        if options.town or options.province or options.year:
            parser.error("--each reads the town and year of every workbook by itself")
        paths = [path for name in options.files for path in (sorted(Path(name).rglob("*.xlsx")) if Path(name).is_dir() else [name])]
        with engine(options) as server:
            pages, unread = newWorkbook.analyse_each(paths, server=server)
        for record, mine, missing in pages:
            newWorkbookPage.write([record], mine, missing)
            say(record, mine)
        print("\n".join([*unread, f"{len(pages)} reports are in {newWorkbookPage.FOLDER.resolve()}. Workbooks that could not be read: {len(unread)}."]))
        return
    try:
        with engine(options) as server:
            records, workbooks, missing = newWorkbook.analyse(options.files, options.town, options.province, options.year, server=server)
    except newWorkbook.Unreadable as problem:
        raise SystemExit(str(problem)) from None
    for record in records:
        say(record, [workbook for workbook in workbooks if workbook["report"] == (record["province"], record["town"], record["year"])])
    for workbook in workbooks:
        say_accounts(workbook)
    print(f"Open {newWorkbookPage.write(records, workbooks, missing).resolve()}")


def add_engine(parser):
    parser.add_argument(
        "--engine",
        choices=("graph", "rules"),
        default="graph",
        help="graph: the local model names the accounts of each sheet and exact arithmetic checks them, about 40 seconds for each workbook. rules: no model, so unusual wording stays unread",
    )


@contextmanager
def engine(options, **changes):
    if options.engine == "rules":
        yield None
        return
    from sampaguita.model.localLlm import LocalServer, ModelRefused, ModelUnavailable

    try:
        with LocalServer(**changes) as server:
            yield server
    except (ModelUnavailable, ModelRefused) as problem:
        raise SystemExit(f"{problem}\nThe reading stopped. Add --engine rules to read without the model.") from None


def say_accounts(workbook):
    from sampaguita.accounting.accountSolver import TIER1, TIER1_UNSCOPED
    from sampaguita.core.auditHarness import SYMBOLIC

    if "accounts" not in workbook:
        print(f"{Path(workbook['file']).name}: read without the model, {SYMBOLIC}")
        return
    read = [answer for answer in workbook["accounts"] if answer.get("cell")]
    proven = sum(answer["evidence"] in (TIER1, TIER1_UNSCOPED) for answer in read)
    print(f"{Path(workbook['file']).name}: {len(read)} of {len(workbook['accounts'])} account amounts read, {proven} of them proven by arithmetic")
    for reading in workbook["readings"]:
        print(f"  {reading['sheet'].strip()}: {reading['provenanceMode']}")


def where_to_look(arguments):
    from sampaguita.clues import graphReadings, leads, leadTests

    parser = argparse.ArgumentParser(
        prog="run.py where-to-look",
        description="Find what deserves a look in the known reports and save it. The first run lets the local model read every known workbook, which takes hours. A stopped run goes on where it ended.",
    )
    parser.add_argument("--test", action="store_true", help="also plant errors on purpose and compare with COA's reports, about a minute more")
    parser.add_argument("--most", type=int, help="let the model read at most this many more workbooks")
    add_engine(parser)
    options = parser.parse_args(arguments)
    contents, records = leads.review()
    print(json.dumps(Counter(record["level"] for record in records), indent=1))
    if options.engine == "graph" and graphReadings.unread_books()[: options.most]:
        with engine(options, questionsAtOnce=AT_ONCE, mmprojOffload=False) as server:
            for progress in graphReadings.read_known(server, options.most):
                print(progress, flush=True)
    likely, waiting = graphReadings.save(), len(graphReadings.unread_books())
    print("The model has read none of the known workbooks, so no line gets a likely meaning." if likely is None else f"{len(likely)} unread lines have a likely meaning. The model has not read {waiting} workbooks yet.")
    if options.test:
        print(json.dumps(leadTests.run(contents, records), indent=1))
