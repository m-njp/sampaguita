import argparse
import json
from collections import Counter
from pathlib import Path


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
    parser.add_argument("--no-suggestions", action="store_true", help="skip what unread lines likely mean, which takes a few minutes on the graphics card")
    parser.add_argument("--each", action="store_true", help="write one report for each town and year; FILE can also be a folder, and no suggestions are made")
    parser.add_argument("--engine", choices=("rules", "graph"), default="rules", help="graph: the local model names the accounts of each sheet and exact arithmetic checks them, about half a minute for each workbook")
    options = parser.parse_args(arguments)
    if options.each and options.engine == "graph":
        parser.error("--engine graph reads the named workbooks one by one, so leave out --each")

    def say(record, mine):
        proven, traced = sum(len(workbook["broken"]) for workbook in mine), len(tracedFindings.findings(record, mine))
        print(f"{record['town']} {record['year']}: {record['level']}, {len(record['places'])} to look at, {proven} totals that do not add up, differences traced: {traced}")

    if options.each:
        if options.town or options.province or options.year:
            parser.error("--each reads the town and year of every workbook by itself")
        paths = [path for name in options.files for path in (sorted(Path(name).rglob("*.xlsx")) if Path(name).is_dir() else [name])]
        pages, unread = newWorkbook.analyse_each(paths)
        for record, mine, missing in pages:
            newWorkbookPage.write([record], mine, missing)
            say(record, mine)
        print("\n".join([*unread, f"{len(pages)} reports are in {newWorkbookPage.FOLDER.resolve()}. Workbooks that could not be read: {len(unread)}."]))
        return
    try:
        records, workbooks, missing = read_named(options)
    except newWorkbook.Unreadable as problem:
        raise SystemExit(str(problem)) from None
    for record in records:
        say(record, [workbook for workbook in workbooks if workbook["report"] == (record["province"], record["town"], record["year"])])
    for workbook in workbooks:
        say_accounts(workbook)
    print(f"Open {newWorkbookPage.write(records, workbooks, missing).resolve()}")
    if options.engine == "rules" and not options.no_suggestions and suggest(workbooks):
        newWorkbookPage.write(records, workbooks, missing)
        print("The report now also says what those lines likely mean. Reload it.")


def read_named(options):
    from sampaguita.clues import newWorkbook

    named = options.files, options.town, options.province, options.year
    if options.engine == "rules":
        return newWorkbook.analyse(*named)
    from sampaguita.model.localLlm import LocalServer, ModelRefused, ModelUnavailable

    try:
        with LocalServer() as server:
            return newWorkbook.analyse(*named, server=server)
    except (ModelUnavailable, ModelRefused) as problem:
        raise SystemExit(f"{problem}\nNothing was read. Leave out --engine graph to read without the model.") from None


def say_accounts(workbook):
    from sampaguita.accounting.accountSolver import TIER1, TIER1_UNSCOPED

    if "accounts" not in workbook:
        return
    read = [answer for answer in workbook["accounts"] if answer.get("cell")]
    proven = sum(answer["evidence"] in (TIER1, TIER1_UNSCOPED) for answer in read)
    print(f"{Path(workbook['file']).name}: {len(read)} of {len(workbook['accounts'])} account amounts read, {proven} of them proven by arithmetic")
    for reading in workbook["readings"]:
        print(f"  {reading['sheet'].strip()}: {reading['provenanceMode']}")


def suggest(workbooks):
    import subprocess

    from sampaguita.model import likelyMeanings

    unread = sum(line["label"] is None for workbook in workbooks for line in workbook["lines"])
    if not unread or not likelyMeanings.can_suggest():
        return False
    print(f"Reading {unread} lines with unknown wording. This takes a few minutes.", flush=True)
    try:
        found = likelyMeanings.new([line for workbook in workbooks for line in workbook["lines"]], [page for workbook in workbooks for page in workbook["statements"]])
    except subprocess.CalledProcessError as problem:
        print("The suggestions could not be made:", problem.stderr.decode("utf8", "replace").strip().splitlines()[-1:])
        return False
    for workbook in workbooks:
        books = {line["book"][:12] for line in workbook["lines"]}
        workbook["likely"] = [suggestion for suggestion in found if suggestion["book"] in books]
    print(f"{len(found)} of them have a likely meaning.")
    return bool(found)


def where_to_look(arguments):
    from sampaguita.clues import leads, leadTests
    from sampaguita.model import likelyMeanings

    parser = argparse.ArgumentParser(prog="run.py where-to-look", description="Find what deserves a look in the known reports and save it.")
    parser.add_argument("--test", action="store_true", help="also plant errors on purpose and compare with COA's reports, about a minute more")
    options = parser.parse_args(arguments)
    contents, records = leads.review()
    print(json.dumps(Counter(record["level"] for record in records), indent=1))
    likely = likelyMeanings.save()
    print("The trained models are not here, so no line gets a likely meaning." if likely is None else f"{len(likely)} unread lines have a likely meaning.")
    if options.test:
        print(json.dumps(leadTests.run(contents, records), indent=1))
