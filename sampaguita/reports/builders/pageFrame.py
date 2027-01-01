"""What every page in results/dashboard shares: the menu, the tidy text, tables and saving."""

import re
from html import escape
from pathlib import Path

from sampaguita.core.shared import RESULTS
from sampaguita.reports.builders.branding import asset

OUT = RESULTS / "dashboard"
MENU_GROUPS = (
    (
        "Review",
        (
            ("index.html", "Where to Look", "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14m5 12 5 5"),
            ("Findings.html", "Discrepancy Review", "M9 12l2 2 4-4m6 2a9 9 0 1 1-18 0 9 9 0 0 1 18 0"),
            (
                "Profile.html",
                "Municipality Profile",
                "M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0M12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5",
            ),
        ),
    ),
    (
        "Findings",
        (
            ("Extraction.html", "Extraction Results", "M3 4h18v16H3zM3 9h18m-9 0v11M3 14h18"),
            ("Explanations.html", "Audit Explanations", "M6 3h8l5 5v13H5V3zM14 3v6h5M9 13h6m-6 4h4"),
            ("Region1-Unsupervised.html", "Region I Differences", "M12 2a10 10 0 1 0 10 10M12 6v6l4 2"),
        ),
    ),
    (
        "Model",
        (
            ("Proofs.html", "Model Proofs", "M3 4v16h18M7 15l4-5 3 3 6-8"),
            ("Teach.html", "Teach Sampaguita", "M4 5h16v11H9l-5 4zM8 9h8m-8 3h5"),
        ),
    ),
)
NUMBER_CELL = re.compile(r"^(?:<b>)?[+\-\u2212]?₱?[\d,]+(?:\.\d+)?(?:\s*/\s*[\d,]+|%| pp)?(?:</b>)?$")


def clean_text(text):
    text = text.replace(" \u00b7 ", ", ")
    text = text.replace("\u00b7", ", ")
    text = text.replace("Benjamini\u2013Hochberg", "Benjamini-Hochberg")
    text = text.replace(" \u2014 ", ": ")
    text = text.replace("\u2014", "N/A")
    text = re.sub(r"(\d)\u2013(\d)", r"\1 to \2", text)
    text = re.sub(r"\b([A-Z]\d?)\u2013([A-Z]\d?)\b", r"\1 to \2", text)
    text = text.replace("\u2013", "-")
    text = re.sub(r"\.\s*,\s*", ". ", text)
    text = re.sub(r"\s+,", ",", text)
    text = re.sub(r",\s*,", ",", text)
    return text


def align_numbers(html):

    def align(match):
        plain = re.sub(r"<[^>]+>", "", match.group(1)).strip()
        if plain and (NUMBER_CELL.match(plain) or plain == "N/A"):
            return f'<td class="num">{match.group(1)}</td>'
        return match.group(0)

    return re.sub(r"<td>([^<]*(?:<(?!/td)[^>]*>[^<]*)*)</td>", align, html)


def table(head, rows, numberColumns=(), classes=None):
    def cell(tag, position, value):
        return f'<{tag} class="num">{value}</{tag}>' if position in numberColumns else f"<{tag}>{value}</{tag}>"

    out = ["<div><table><thead><tr>", *(cell("th", position, header) for position, header in enumerate(head)), "</tr></thead><tbody>"]
    for rowPosition, row in enumerate(rows):
        opening = f'<tr class="{classes[rowPosition]}">' if classes and classes[rowPosition] else "<tr>"
        out.append(opening + "".join(cell("td", position, value) for position, value in enumerate(row)) + "</tr>")
    return "".join(out) + "</tbody></table></div>"


def icon(path):
    return f'<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="{path}"/></svg>'


def controls(currentHref, folder=""):
    """Header controls shared by every page: Reading Guide (Discrepancy Review only) and the grouped Reports menu."""
    groups = "".join(
        f"<section><h2>{escape(group)}</h2>"
        + "".join(
            f'<a href="{folder}{href}"{' aria-current="page"' if href == currentHref else ""}>{icon(drawing)}{escape(label)}</a>'
            for href, label, drawing in links
        )
        + "</section>"
        for group, links in MENU_GROUPS
    )
    guide = (
        '<button class="guide" id="guide-open" aria-label="Reading guide">'
        '<svg><use href="#i-guide"/></svg><span>Reading Guide</span></button>'
        if currentHref == "Findings.html"
        else ""
    )
    return (
        '<div class="controls">'
        + guide
        + '<details class="reports"><summary>'
        + icon("M3 19V5q0-1 1-1h6l2 3h8q1 0 1 1v3M3 19l2-8h17l-2 8Z")
        + "<span>Reports</span>"
        + '<svg class="icon chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>'
        + f'</summary><nav aria-label="Research reports">{groups}</nav></details></div>'
    )


def finish(page, isStudy=True):
    if isStudy:
        page = page.replace('id="back" href="../index.html"', 'id="back" href="index.html"', 1)
    page = page.replace("</style>", asset("studyExtra.css") + "</style>", 1)
    return clean_text(page)


def write_page(path, page, folder=""):
    """Add the shared header, styles and script to a finished page, then save it. The folder leads back to the dashboard."""
    path = Path(path)
    head = controls(path.name if not folder else "", folder)
    page, replaced = re.subn(r'<a class="back" id="back".*?</a>', lambda _: head, page, count=1, flags=re.S)
    if not replaced:
        page = page.replace("<!--controls-->", head, 1)
    page = page.replace("</style>", asset("dashboard.css") + "</style>", 1)
    page = page.replace("</body>", f"<script>{asset('dashboard.js')}</script></body>", 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf8")
