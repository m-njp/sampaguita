"""Write every page of the offline dashboard."""

import json
from decimal import Decimal
from html import escape
from string import Template

from sampaguita.reports.builders import lookPage, municipalityProfile, questionPage, studyPages
from sampaguita.reports.builders.branding import asset, report_page, screen
from sampaguita.reports.builders.pageFrame import (
    MENU_GROUPS,
    OUT,
    align_numbers,
    finish,
    table,
    write_page,
)
from sampaguita.reports.builders.panelReading import load, read_panel, unknown_captions
from sampaguita.reports.builders.reviewFindings import all_findings

LANDING = ("index.html", "Findings.html")


def name_of(text):
    return escape(text.replace("_", " ").title())


def outside_link(href, label):
    return f'<a href="{escape(href)}" target="_blank" rel="noopener">{label}</a>'


def build_differences_page(panel, captions):
    explained, unresolved = panel["explained"], panel["unresolved"]
    openRows = [
        [
            f"<b>{escape(gap['town'])}</b> ({escape(gap['province'])})",
            str(gap["year"]),
            name_of(gap["line"]),
            f"₱{Decimal(gap['workbook']):,.2f}",
            f"₱{Decimal(gap['pdf']):,.2f}",
            f'<span class="worse">₱{Decimal(gap["diff"]):+,.2f}</span>',
            outside_link(gap["pdf_href"], f"PDF p. {escape(gap['page'])}")
            + ", "
            + outside_link(gap["book_href"], f"Workbook {escape(gap['cell'])}"),
        ]
        for gap in unresolved
    ]
    explainedRows = [
        [
            f"{escape(gap['town'])} ({escape(gap['province'])})",
            str(gap["year"]),
            name_of(gap["line"]),
            f"₱{Decimal(gap['workbook']):,.2f}",
            f"₱{Decimal(gap['pdf']):,.2f}",
            f"₱{Decimal(gap['diff']):+,.2f}",
            f"{name_of(gap['transfer_cls'])} ({escape(gap['transfer_cell'])})",
        ]
        for gap in explained
    ]
    captionRows = [
        [
            escape(caption["text"]),
            escape(caption["role"].title()),
            escape((caption.get("section") or "Unknown").title()),
            escape(caption["group"]),
            name_of(caption.get("top") or "N/A"),
        ]
        for caption in captions
    ]
    headers = ["Municipality", "FY", "Account", "Workbook", "Summary PDF", "Difference"]
    body = [
        f"<p>{panel['checked']} workbook figures checked against the Executive Summaries: "
        f"{len(explained)} differences explained by a transfer to the centavo, {len(unresolved)} unresolved.</p>",
        "<h2>Unresolved Differences</h2>",
        table([*headers, "Sources"], openRows, numberColumns=(1, 3, 4, 5)),
        "<h2>Explained by Transfers</h2>",
        table([*headers, "Matching Transfer"], explainedRows, numberColumns=(1, 3, 4, 5)),
        "<h2>Unknown Captions</h2>",
        table(["Caption", "Statement", "Section", "Municipality", "Top Class"], captionRows),
    ]
    return finish(report_page("Region I Differences", "".join(body)))


def build_findings_page(records):
    payload = json.dumps(records, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    body = Template(asset("index.html")).substitute(
        findings=payload, script=asset("index.js"), landscape=asset("landscape.svg")
    )
    return finish(screen("Discrepancy Review", body, "<!--controls-->", "index"), isStudy=False)


def build_all():
    OUT.mkdir(parents=True, exist_ok=True)
    panel = read_panel()
    records = all_findings(panel)
    pages = {
        "index.html": lookPage.build(load(lookPage.LEADS), records),
        "Findings.html": build_findings_page(records),
        "Region1-Unsupervised.html": build_differences_page(panel, unknown_captions()),
    }
    studies = (studyPages.extraction, studyPages.proofs, studyPages.explanations)
    for (href, label, _), make in zip(studyPages.PAGES, studies, strict=True):
        pages[href] = finish(report_page(label, align_numbers(make())))
    profileSources = [
        (href, label, group, pages[href])
        for group, links in MENU_GROUPS
        for href, label, _ in links
        if href in pages and href not in LANDING
    ]
    if questionPage.QUESTIONS.exists():
        questions = load(questionPage.QUESTIONS)
        page = finish(report_page("Teach Sampaguita", questionPage.render(questions)))
        pages["Teach.html"] = questionPage.with_questions(page, questions)
    pages["Profile.html"] = finish(
        report_page("Municipality Profile", municipalityProfile.render(profileSources, records))
    )
    for href, page in pages.items():
        write_page(OUT / href, page)
    return dict(index=str(OUT / "index.html"), total_findings=len(records), pages_written=sorted(pages))
