"""Municipality Profile page: everything the other dashboard pages say about one place, grouped by category.

It reads the finished pages rather than their sources, so the profile always shows exactly what the pages
show. A table row or case belongs to a place when the shared place matcher finds that place in it.
"""

import json
from html.parser import HTMLParser
from string import Template

from sampaguita.reports.builders.branding import asset
from sampaguita.reports.builders.places import all_places, places_in

CASE_EXCERPT = 600


class PageItems(HTMLParser):
    """Table rows and cases (top-level details) inside a page's article, with the section they sit in."""

    def reset(self):
        """HTMLParser calls this when it starts, so the parser's own state is set here."""
        super().reset()
        self.items = []
        self.inArticle = False
        self.section = ""
        self.headingText = None
        self.caseDepth = 0
        self.caseSummary = None
        self.caseText = []
        self.summaryText = None
        self.tables = []
        self.cellText = None
        self.rowCells = None
        self.rowIsHeader = False

    def handle_starttag(self, tag, attributes):
        if tag == "article":
            self.inArticle = True
        if not self.inArticle:
            return
        if tag == "h2" and not self.caseDepth:
            self.headingText = []
        elif tag == "details":
            self.caseDepth += 1
            if self.caseDepth == 1:
                self.caseSummary, self.caseText = None, []
        elif tag == "summary" and self.caseDepth == 1 and self.caseSummary is None:
            self.summaryText = []
        elif tag == "table" and not self.caseDepth:
            self.tables.append(dict(header=None))
        elif tag == "tr" and self.tables and not self.caseDepth:
            self.rowCells, self.rowIsHeader = [], False
        elif tag in ("td", "th") and self.rowCells is not None:
            self.cellText = []
            self.rowIsHeader = self.rowIsHeader or tag == "th"
        elif tag in ("br", "p", "li", "tr") and self.caseDepth:
            self.caseText.append(" ")

    def handle_endtag(self, tag):
        if not self.inArticle:
            return
        if tag == "article":
            self.inArticle = False
        elif tag == "h2" and self.headingText is not None:
            self.section = " ".join("".join(self.headingText).split())
            self.headingText = None
        elif tag == "summary" and self.summaryText is not None:
            self.caseSummary = " ".join("".join(self.summaryText).split())
            self.summaryText = None
        elif tag == "details" and self.caseDepth:
            self.caseDepth -= 1
            if not self.caseDepth and self.caseSummary:
                body = " ".join("".join(self.caseText).split())
                self.items.append(
                    dict(kind="case", section=self.section, summary=self.caseSummary, body=body[:CASE_EXCERPT])
                )
        elif tag in ("td", "th") and self.cellText is not None:
            self.rowCells.append(" ".join("".join(self.cellText).split()))
            self.cellText = None
        elif tag == "tr" and self.rowCells is not None:
            table = self.tables[-1]
            if self.rowIsHeader and table["header"] is None:
                table["header"] = self.rowCells
            elif self.rowCells:
                self.items.append(
                    dict(kind="row", section=self.section, header=table["header"] or [], cells=self.rowCells)
                )
            self.rowCells = None

    def handle_data(self, data):
        if self.headingText is not None:
            self.headingText.append(data)
        if self.summaryText is not None:
            self.summaryText.append(data)
        elif self.caseDepth:
            self.caseText.append(data)
        if self.cellText is not None:
            self.cellText.append(data)


def page_items(html):
    parser = PageItems()
    parser.feed(html)
    return parser.items


def collect(pages, records):
    """pages: [(href, label, group, html)] in menu order. records: the Discrepancy Review findings."""
    byPlace = {}
    for record in records:
        byPlace.setdefault(record["town"], {}).setdefault("index.html", []).append(
            dict(
                kind="finding",
                year=record["year"],
                title=record["title"],
                status=record["status"],
                amount=record["amount"],
                findingKind=record["kind"],
            )
        )
    for href, _, _, html in pages:
        for item in page_items(html):
            text = item["summary"] if item["kind"] == "case" else ", ".join(item["cells"])
            for place in places_in(text):
                byPlace.setdefault(place, {}).setdefault(href, []).append(item)
    return byPlace


def render(pages, records):
    data = dict(
        places=all_places(),
        pages=[dict(href="index.html", label="Discrepancy Review", group="Review")]
        + [dict(href=href, label=label, group=group) for href, label, group, _ in pages],
        byPlace=collect(pages, records),
    )
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return Template(asset("profile.html")).substitute(data=payload, script=asset("profile.js"))
