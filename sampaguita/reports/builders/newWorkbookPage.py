"""The report for workbooks Sampaguita has not seen: where to look, what does not add up, and what was read."""

import re
from collections import defaultdict
from html import escape

from sampaguita.clues.leads import READABLE
from sampaguita.reports.builders import leadWording, lookPage
from sampaguita.reports.builders.findingWording import (
    broken_total_proven,
    broken_total_reason,
    plain_caption,
)
from sampaguita.reports.builders.pageFrame import OUT, write_page

FOLDER = OUT / "analysed"
BACK = "../../../"
MOST_LINES = 12


def proven(workbook):
    """Totals of the workbook that do not add up, the largest gap first, with every printed figure behind them."""
    out = []
    for record in workbook["broken"]:
        item = record["failed"][0]
        figures = [item["total"], *(part for part in item["parts"] if part["value"])][:MOST_LINES]
        rows = [
            dict(
                page=leadWording.line_name(figure["caption"]),
                amount=leadWording.exact(figure["value"]),
                where=f"{record['report_year']} report, sheet {figure['sheet'].strip()}, cell {figure['cell']}",
                href=lookPage.link(workbook["file"], BACK),
            )
            for figure in figures
        ]
        year = f" in the {record['year']} Column" if record["year"] != record["report_year"] else ""
        title = f"{plain_caption(item['total']['caption'])} Does Not Add Up{year}"
        text = f"{broken_total_proven(record, [])} {broken_total_reason(record)}"
        out.append(dict(title=title, text=text, rows=rows, gap=abs(float(item["gap"]))))
    return sorted(out, key=lambda error: -error["gap"])


def use_of(page):
    if page["scaled"]:
        return "Left out. Its amounts are in thousands."
    if not page["figures"]:
        return "No amounts found."
    name = leadWording.PAGES[page["statement"]] if page["statement"] in READABLE else "Not one of the five statements, so it was not compared."
    notes = [f"Hidden. {name}" if page["hidden"] else name]
    if page["untitled"]:
        notes = [f"{name}. It has no title, but its totals prove it."]
    if page["misread"]:
        notes.append(f"{page['misread']:,} amounts were left out because two readings differ.")
    return " ".join(notes)


def what_was_read(workbooks):
    tables = []
    for workbook in workbooks:
        rows = "".join(f"<tr><td>{escape(page['sheet'])}</td><td>{escape(use_of(page))}</td><td class=\"num\">{page['figures']:,}</td></tr>" for page in workbook["pages"])
        name = f"<p>{escape(workbook['file'].rsplit('/', 1)[-1])}</p>" if len(workbooks) > 1 else ""
        tables.append(f"{name}<div><table><thead><tr><th>Sheet</th><th>Read As</th><th class=\"num\">Amounts</th></tr></thead><tbody>{rows}</tbody></table></div>")
    return f'<details class="look-tests" open><summary>What Was Read</summary>{"".join(tables)}</details>'


def file_name(records):
    first = min(records, key=lambda record: (record["town"], record["year"]))
    name = re.sub(r"[^\w]+", "-", f"{first['town']} {first['year']}").strip("-")
    return f"{name}-and-{len(records) - 1}-More.html" if len(records) > 1 else f"{name}.html"


def write(records, workbooks, missing):
    """Save the report for these workbooks and say where it is."""
    errors = defaultdict(list)
    for workbook in workbooks:
        province, town, year = workbook["report"]
        errors[lookPage.place_name(dict(province=province, town=town)), year] += proven(workbook)
    likely = [
        line | dict(zip(("province", "town", "year"), workbook["report"], strict=True), file=workbook["file"])
        for workbook in workbooks
        for line in workbook.get("likely", [])
    ]
    reports = lookPage.look_data(records, errors, back=BACK, region=lambda record: "New", likely=lookPage.likely_lines(likely, BACK))
    notes = "".join(f"<p>{escape(line)}</p>" for line in missing)
    path = FOLDER / file_name(records)
    write_page(path, lookPage.finished(reports, below=notes + what_was_read(workbooks)), folder="../")
    return path
