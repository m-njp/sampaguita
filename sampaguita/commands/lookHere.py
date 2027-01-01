"""Commands behind the page Where to Look."""

import argparse
import json
from collections import Counter


def read_figures(arguments):
    from sampaguita.facts import figureStore

    sheets, figures = figureStore.build()
    print(json.dumps(dict(sheets=sheets, figures=figures, saved=figureStore.STORE.as_posix()), indent=1))


def analyse(arguments):
    """run.py analyse FILE [FILE ...]"""
    from sampaguita.clues import newWorkbook
    from sampaguita.reports.builders import newWorkbookPage

    parser = argparse.ArgumentParser(prog="run.py analyse", description="Read workbooks Sampaguita has not seen and write a report of where to look.")
    parser.add_argument("files", nargs="+", metavar="FILE", help="Excel workbook with financial statements")
    parser.add_argument("--town", default="", help="the town, when the titles do not name it")
    parser.add_argument("--province", default="", help="the province, when the town is not clear without it")
    parser.add_argument("--year", type=int, help="the year of the report, when the titles do not print it")
    parser.add_argument("--no-suggestions", action="store_true", help="skip what unread lines likely mean, which takes a few minutes on the graphics card")
    options = parser.parse_args(arguments)
    try:
        records, workbooks, missing = newWorkbook.analyse(options.files, options.town, options.province, options.year)
    except newWorkbook.Unreadable as problem:
        raise SystemExit(str(problem)) from None
    for record in records:
        proven = sum(len(workbook["broken"]) for workbook in workbooks if workbook["report"] == (record["province"], record["town"], record["year"]))
        print(f"{record['town']} {record['year']}: {record['level']}, {len(record['places'])} to look at, {proven} totals that do not add up")
    print(f"Open {newWorkbookPage.write(records, workbooks, missing).resolve()}")
    if not options.no_suggestions and suggest(workbooks):
        newWorkbookPage.write(records, workbooks, missing)
        print("The report now also says what those lines likely mean. Reload it.")


def suggest(workbooks):
    """Add what unread lines likely mean to each workbook. The report is already written, so a failure here loses nothing."""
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
    """run.py where-to-look [--test]"""
    from sampaguita.clues import leads, leadTests
    from sampaguita.model import likelyMeanings

    parser = argparse.ArgumentParser(prog="run.py where-to-look", description="Find what deserves a look and save it for the page.")
    parser.add_argument("--test", action="store_true", help="also plant errors on purpose and compare with COA's reports, about a minute more")
    options = parser.parse_args(arguments)
    contents, records = leads.review()
    print(json.dumps(Counter(record["level"] for record in records), indent=1))
    likely = likelyMeanings.save()
    print("The trained models are not here, so no line gets a likely meaning." if likely is None else f"{len(likely)} unread lines have a likely meaning.")
    if options.test:
        print(json.dumps(leadTests.run(contents, records), indent=1))
