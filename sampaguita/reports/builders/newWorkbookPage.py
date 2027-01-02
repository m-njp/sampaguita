import re
from decimal import Decimal
from html import escape
from pathlib import Path

from sampaguita.clues.leads import READABLE
from sampaguita.core.policy import load_policy
from sampaguita.core.shared import RESULTS
from sampaguita.reports.builders import leadWording, tracedFindings
from sampaguita.reports.builders.findingWording import (
    broken_total_proven,
    broken_total_reason,
    plain_caption,
)
from sampaguita.reports.builders.reportPage import report_page, write_page
from sampaguita.reports.builders.yearsChart import years_chart

FOLDER = RESULTS / "dashboard" / "analysed"
NAMES_LINES = ("money moved", "property not explained")
NOTHING_FOUND = {
    "As Expected": "Every total that could be checked adds up, and no line stands out.",
    "Can't Tell": "There is too little to compare this report with.",
}


def table(head, rows):
    def line(tag, kind, cells):
        columns = "".join(f"<{tag}{' class="amount"' if position == 1 else ''}>{escape(str(cell))}</{tag}>" for position, cell in enumerate(cells))
        return f"<tr{f' class="{kind}"' if kind else ''}>{columns}</tr>"

    return f'<div class="table"><table><thead>{line("th", "", head)}</thead><tbody>{"".join(line("td", *row) for row in rows)}</tbody></table></div>'


def workbook_links(files):
    return "".join(
        f'<p><a href="{escape(Path(file).resolve().as_uri())}" target="_blank" rel="noopener">Open {escape(Path(file).name)}</a></p>'
        for file in dict.fromkeys(files)
    )


def bullets(title, lines):
    items = "".join(f"<li>{escape(line)}</li>" for line in lines)
    return f'<div class="reasons"><h3>{escape(title)}</h3><ul>{items}</ul></div>' if lines else ""


def broken_total(record):
    item = record["failed"][0]
    printed, gap = Decimal(item["total"]["value"]), Decimal(item["gap"])
    name = plain_caption(item["total"]["caption"])
    year = f" in the {record['year']} Column" if record["year"] != record["report_year"] else ""

    def row(kind, caption, amount, cell=""):
        return kind, (caption, leadWording.exact(amount), cell)

    rows = [row("", leadWording.line_name(part["caption"]), Decimal(part["value"]), part["cell"]) for part in item["parts"] if part["value"]]
    rows += [
        row("total", "Sum of These Lines", printed - gap),
        row("total", "Printed Total", printed, item["total"]["cell"]),
        row("gap", "Difference", gap),
    ]
    body = (
        f"<p>{escape(broken_total_proven(record, []))}</p>"
        + table((item["total"]["sheet"].strip(), "Amount", "Cell"), rows)
        + f"<p>{escape(broken_total_reason(record))}</p>"
        + workbook_links([record["file"]])
    )
    return dict(group="Does Not Add Up", name=name + year, note=leadWording.exact(abs(gap)), title=f"{name} Does Not Add Up{year}", body=body)


def traced(part):
    rows = [(kind, (leadWording.line_name(name), leadWording.exact(amount), cell)) for kind, name, amount, cell in part["rows"]]
    body = (
        f"<p>{escape(part['words'])}</p>"
        + table((part["place"], "Amount", "Cell"), rows)
        + f'<p class="quiet">{escape(part.get('reviewed', tracedFindings.REVIEWED))}</p>'
        + workbook_links(part["files"])
    )
    return dict(group=part["group"], name=part["name"], note=leadWording.pesos(float(abs(part["gap"]))), title=part["name"], body=body)


def printed_row(printed, isNamed):
    words = leadWording.MEASURES.get(printed["measure"], "")
    page = leadWording.page_name(printed) + leadWording.fund_words(printed) + (f", {words}" if words else "")
    name = f"{leadWording.line_name(printed['caption'])}, {page}" if isNamed else page
    return "", (f"{name}, {printed['year']}", leadWording.exact(printed["amount"]), f"{printed['report_year']} report, sheet {printed['sheet'].strip()}, {printed['cell']}")


def lead(record, place):
    clues = place["clues"]
    cells = {(printed["file"], printed["sheet"], printed["cell"]): printed for clue in reversed(clues) for printed in reversed(clue["printed"])}
    shown = list(reversed(cells.values()))
    name = leadWording.line_name(clues[0]["printed"][-1]["caption"])
    isNamed = any(clue["kind"] in NAMES_LINES for clue in clues)
    moved = [f"{leadWording.line_name(line['caption'])}: {leadWording.pesos(line['amount'])}" for line in place["moved_with"]]
    body = (
        "".join(f"<p>{escape(leadWording.sentence(clue))}</p>" for clue in clues)
        + years_chart(name, place["history"], record["year"], place["expected"])
        + table(("Printed On", "Amount", "Cell"), [printed_row(printed, isNamed) for printed in shown])
        + bullets("Lines That Moved the Same Way", moved)
        + bullets("Possible Reasons", leadWording.reasons(clues))
        + workbook_links(printed["file"] for printed in shown)
    )
    return dict(group="Worth a Look", name=name, note=place["level"], title=name, body=body)


def likely_meanings(found, file):
    names = load_policy().accounts
    rows = "".join(
        f"<tr><td>{escape(line['caption'])}</td><td>{escape(names[line['label']]['name'])}</td><td>{escape(line['sheet'].strip())}, row {escape(str(line['row']))}</td></tr>"
        for line in found
    )
    body = (
        "<p>These lines use wording Sampaguita does not know, so they are not in any total. Please check the suggested meanings.</p>"
        f'<div class="table"><table><thead><tr><th>Line</th><th>Likely Meaning</th><th>Place</th></tr></thead><tbody>{rows}</tbody></table></div>'
        + workbook_links([file])
    )
    return dict(group="The Workbook", name="Likely Meanings", note=str(len(found)), title="Likely Meanings", body=body)


def use_of(page):
    if page["scaled"]:
        return "Left out, its amounts are in thousands"
    if not page["figures"]:
        return "No amounts found"
    notes = [leadWording.PAGES[page["statement"]] if page["statement"] in READABLE else "Not compared, not one of the five statements"]
    if page["hidden"]:
        notes.append("hidden sheet")
    if page["untitled"]:
        notes.append("no title, proven by its totals")
    if page["misread"]:
        notes.append(f"{page['misread']:,} amounts left out, two readings differ")
    return ", ".join(notes)


def what_was_read(workbook):
    rows = [("", (page["sheet"].strip(), f"{page['figures']:,}", use_of(page))) for page in workbook["pages"]]
    return table(("Sheet", "Amounts", "Read As"), rows) + workbook_links([workbook["file"]])


def parts_of(record, workbooks, missing):
    mine = [workbook for workbook in workbooks if workbook["report"] == (record["province"], record["town"], record["year"])]
    broken = sorted((broken for workbook in mine for broken in workbook["broken"]), key=lambda broken: -abs(Decimal(broken["failed"][0]["gap"])))
    traces = [traced(part) for part in tracedFindings.findings(record, mine)]
    questions = [part for part in traces if part["group"] == tracedFindings.QUESTION]
    slips = [part for part in traces if part["group"] == tracedFindings.ADD_UP]
    gaps = [part for part in traces if part["group"] == tracedFindings.AGAINST]
    found = [*questions, *map(broken_total, broken), *slips, *gaps, *(lead(record, place) for place in record["places"])]
    notes = [*([] if found else [NOTHING_FOUND[record["level"]]]), *missing]
    likely = [likely_meanings(workbook["likely"], workbook["file"]) for workbook in mine if workbook.get("likely")]
    read = "".join(f"<p>{escape(note)}</p>" for note in notes) + "".join(what_was_read(workbook) for workbook in mine)
    count = sum(page["figures"] for workbook in mine for page in workbook["pages"])
    return [*found, *likely, dict(group="The Workbook", name="What Was Read", note=f"{count:,} amounts", title="What Was Read", body=read)]


def render(records, workbooks, missing):
    menu, articles = [], []
    for position, record in enumerate(sorted(records, key=lambda record: (record["town"], record["year"]))):
        report = f"{record['town']} {record['year']}"
        menu.append(f"<h2>{escape(report)}</h2>")
        group = None
        for part in parts_of(record, workbooks, missing if position == 0 else []):
            if part["group"] != group:
                group = part["group"]
                menu.append(f"<h3>{group}</h3>")
            name = f"part-{len(articles) + 1}"
            menu.append(f'<a href="#{name}">{escape(part["name"])}<span>{escape(part["note"])}</span></a>')
            articles.append(f'<article class="panel" id="{name}"><header><p class="quiet">{escape(report)}</p><h1>{escape(part["title"])}</h1></header>{part["body"]}</article>')
    return f'<div class="view"><nav class="panel" aria-label="In This Report">{"".join(menu)}</nav><div>{"".join(articles)}</div></div>'


def file_name(records):
    first = min(records, key=lambda record: (record["town"], record["year"]))
    name = re.sub(r"[^\w]+", "-", f"{first['town']} {first['year']}").strip("-")
    return f"{name}-and-{len(records) - 1}-More.html" if len(records) > 1 else f"{name}.html"


def write(records, workbooks, missing):
    title = ", ".join(sorted({f"{record['town']} {record['year']}" for record in records}))
    return write_page(FOLDER / file_name(records), report_page(title, render(records, workbooks, missing), "analysis.css", "analysis.js"))
