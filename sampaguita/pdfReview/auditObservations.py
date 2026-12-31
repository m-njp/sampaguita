"""COA's own audit observations from the Executive Summary PDFs: exact words, page, amounts and a suggested type.

The text is cut only at the numbering and headings COA prints. Every observation is a word-for-word stretch of one
document, so each can be checked against its page.
"""

import json
import re
from collections import defaultdict
from pathlib import Path

PAGES = Path("cache/pages.jsonl")
OUT = Path("reference/coaObservations.jsonl")
SECTION = re.compile(
    r"(?im)^[ \t]*(?:[A-Z\d]{1,3}[.)][ \t]*)?(?:the following (?:is|are) (?:the )?)?(?:summary (?:of )?)?(?:the )?(?:total )?(?:significant |other |major )*(?:audit )?"
    r"(?:observations?|findings)(?: and (?:audit )?recommendations?)?[ \t]*:?[ \t]*$"
)
AFTER = re.compile(
    r"(?im)^[ \t]*(?:[A-Z\d]{1,3}[.)][ \t]*)?(?:summary of )?(?:total |audit )*(?:(?:status of )?(?:the )?(?:implementation of )?(?:the )?prior years?[’'` ]?s?|"
    r"(?:audit )?suspensions?,|status of (?:audit )?suspensions?|status of (?:the )?implementation|enforcement of (?:cash )?settlements?|settlement of accounts)"
)
ITEM = re.compile(r"(?m)^[ \t]*(?:(\d{1,2}|[a-zA-Z])[.)]|\d{1,2}\.(\d{1,2})\.?)[ \t]+(?=\S)")
STYLES = (
    lambda mark: int(mark[1]) if mark[1] and mark[1].isdigit() else None,
    lambda mark: ord(mark[1]) - 96 if mark[1] and mark[1].islower() else None,
    lambda mark: ord(mark[1]) - 64 if mark[1] and mark[1].isupper() else None,
    lambda mark: int(mark[2]) if mark[2] else None,
)
ADVICE = re.compile(
    r"(?im)\b(?:we|it was|the audit team|the auditors?|audit team)\s+(?:have\s+|has\s+|also\s+|further\s+|therefore\s+)*(?:recommend|reiterat)|"
    r"^[ \t]*(?:recommendations?\s*:|we (?:advised|enjoined))"
)
AMOUNT = re.compile(r"(?:₱|P|Php|PhP|PHP)\s?(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2})")
PAGE_NUMBER = re.compile(r"(?m)^[ \t]*(?:\d{1,3}|[ivx]{1,5})[ \t]*\r?$")


def documents():
    grouped = defaultdict(list)
    with open(PAGES, encoding="utf8") as stream:
        for text in stream:
            page = json.loads(text)
            grouped[page["file"]].append(page)
    for pages in grouped.values():
        yield sorted(pages, key=lambda page: page["page"])


def joined(pages):
    """The whole document as one text, with the start of each page."""
    text, starts = "", []
    for page in pages:
        starts.append((len(text), page["page"]))
        text += (page["text"] or "").replace("\r", " ") + "\n"
    return text, starts


def page_at(starts, position):
    return max((start, page) for start, page in starts if start <= position)[1]


def section_of(text):
    """The stretch of text under COA's observations heading, or None when no such heading is printed."""
    best = None
    for heading in SECTION.finditer(text):
        after = AFTER.search(text, heading.end())
        stretch = (heading.end(), after.start() if after else len(text))
        if best is None or stretch[1] - stretch[0] > best[1] - best[0]:
            best = stretch
    return best


def numbered(text, start, end):
    """Top-level items in printed order: 1, 2, 3 or a, b, c or A, B, C or 4.1, 4.2.

    A report may number its recommendations too. Those lists stand inside an observation, so the list that starts first
    is the outer one. A single number is a list only when the report has no other.
    """
    marks = [mark for mark in ITEM.finditer(text, start, end) if not ADVICE.match(text, mark.end())]
    lists = []
    for number in STYLES:
        chosen = []
        for mark in marks:
            if number(mark) == len(chosen) + 1:
                chosen.append((mark.start(), mark.end()))
        if chosen:
            lists.append(chosen)
    return min([chosen for chosen in lists if len(chosen) > 1] or lists, default=[])


def observations(pages):
    text, starts = joined(pages)
    stretch = section_of(text)
    if not stretch:
        return []
    items = numbered(text, *stretch)
    found = []
    for position, (start, after) in enumerate(items):
        end = items[position + 1][0] if position + 1 < len(items) else stretch[1]
        advice = ADVICE.search(text, after, end)
        body = text[after : advice.start() if advice else end]
        quote = " ".join(PAGE_NUMBER.sub(" ", body).split())
        if len(quote) < 40:
            continue
        found.append(
            dict(
                id=f"{pages[0]['town']}|{pages[0]['year']}|{position + 1}",
                town=pages[0]["town"],
                year=int(pages[0]["year"]),
                file=pages[0]["file"],
                page=page_at(starts, after),
                quote=quote,
                amounts=[amount.replace(",", "") for amount in AMOUNT.findall(quote)],
                has_advice=bool(advice),
            )
        )
    return found


def build():
    records, missing = [], []
    for pages in documents():
        found = observations(pages)
        records += found
        if not found:
            missing.append(pages[0]["file"])
    return records, missing
