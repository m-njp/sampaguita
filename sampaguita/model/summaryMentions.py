import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from sampaguita.core.shared import CACHE

ROOT = Path("artifacts/model/summaryMatcher")
MENTIONS = ROOT / "mentions.jsonl"
CELLS = ROOT / "cells.jsonl"
SEALED_TOWNS = 6
SETTING_TOWNS = 5
SMALLEST = 100_000
ROUND = 100_000
AMOUNT = re.compile(r"(?<![\d,.])\(?(?:₱|P|PhP|Php)?\s?\(?(\d{1,3}(?:,\s?\d{3})+(?:\.\d{2})?)\)?(?!\d|,\d)")
OTHER_UNIT = re.compile(r"\s*-?\s*(?:hectares?|has?\b|sq|households?|inhabitants|residents)", re.IGNORECASE)
SURELY_PESOS = 100_000_000
ANY_NUMBER = re.compile(r"\d[\d,]*\.\d+|\d{1,3}(?:,\d{3})+|\d{5,}")
YEAR = re.compile(r"(?<!\d)20[0-3]\d(?!\d)")
LINES_BEFORE = 2
HEADER_REACH = 14
MOST_WORDS = 60
TITLES = {
    "position": "financial position",
    "performance": "financial performance",
    "cash": "cash flows",
    "changes": "changes in equity",
    "budget": "budget and actual",
    "obligations": "appropriations and obligations",
    "property": "property",
    "schedule": "schedule",
    "trial": "trial balance",
}
FUNDS = {"all": "all funds", "gf": "general fund", "sef": "special education fund", "tf": "trust fund", "eliminations": "eliminations"}


def centavos(text):
    return round(Decimal(text.replace(",", "").replace(" ", "")) * 100)


def part_of(towns):
    ranked = sorted(towns, key=lambda town: hashlib.sha256(f"summary-matching|{town}".encode()).hexdigest())
    return {
        town: "sealed" if place < SEALED_TOWNS else "setting" if place < SEALED_TOWNS + SETTING_TOWNS else "training" for place, town in enumerate(ranked)
    }


def hide(text):
    return " ".join(ANY_NUMBER.sub("#", text).replace("₱", "").split())


def shorten(text):
    return " ".join(text.split()[-MOST_WORDS:])


def header_years(lines, position):
    for place in range(position - 1, max(-1, position - HEADER_REACH), -1):
        found = YEAR.findall(lines[place])
        if len(found) >= 2 and len(AMOUNT.findall(lines[place])) < 2:
            return " ".join(found[:4])
    return ""


def describe(lines, position, match, place, count, reportYear):
    line = lines[position]
    marked = f"{hide(line[: match.start()])} [amount] {hide(line[match.end() :])}".strip()
    before = shorten(" / ".join(hide(text) for text in lines[max(0, position - LINES_BEFORE) : position]))
    years = header_years(lines, position)
    return dict(
        row=hide(line[: match.start()]).replace("#", "").strip(" P()"),
        years=years,
        place=place,
        count=count,
        text=f"Report {reportYear}. Columns: {years or 'none'}. Before: {before}. Amount {place + 1} of {count}: {shorten(marked)}",
    )


def is_change(amounts, place):
    others = [amount for position, amount in enumerate(amounts) if position != place]
    return place >= 2 and any(abs(abs(first - second) - amounts[place]) <= 1 for position, first in enumerate(others) for second in others[position + 1 :])


def is_pesos(line, match):
    if OTHER_UNIT.match(line, match.end()):
        return False
    return "₱" in match[0] or "P" in match[0] or "." in match[1] or centavos(match[1]) >= SURELY_PESOS


def read_mentions(pages):
    for page in pages:
        lines = [" ".join(line.split()) for line in page["text"].splitlines()]
        lines = [line for line in lines if line]
        for position, line in enumerate(lines):
            matches = list(AMOUNT.finditer(line))
            amounts = [centavos(match[1]) for match in matches]
            for place, match in enumerate(matches):
                if amounts[place] < SMALLEST or not is_pesos(line, match) or is_change(amounts, place):
                    continue
                yield dict(
                    id=f"{page['town']}|{page['year']}|{page['page']}|{position}|{place}",
                    town=page["town"],
                    reportYear=int(page["year"]),
                    page=int(page["page"]),
                    amount=amounts[place],
                    line=line,
                    **describe(lines, position, match, place, len(matches), page["year"]),
                )


def cell_text(figure):
    year = str(figure["year"]) if figure["year"] else "year not stated"
    words = [TITLES.get(figure["statement"], figure["statement"]), figure["line"] or figure["caption"] or "no caption", year, FUNDS.get(figure["fund"], "fund not stated")]
    if figure["measure"] != "amount":
        words.append(figure["measure"])
    return " | ".join(" ".join(word.split()) for word in words)


def read_cells(figures, wanted):
    reports = defaultdict(lambda: defaultdict(set))
    for figure in figures:
        key = figure["town"], figure["report_year"]
        if key in wanted and not figure["hidden"]:
            amount = abs(round(Decimal(str(figure["amount"])) * 100))
            reports[key][cell_text(figure)].add(amount)
    return reports


def label(mention, holders, gaps):
    workbookAmount = gaps.get((mention["town"], mention["reportYear"], mention["page"], mention["amount"]))
    if workbookAmount is not None:
        return sorted(holders.get(workbookAmount, ())) or None, "gap"
    if mention["amount"] % ROUND == 0:
        return None, "round"
    return sorted(holders.get(mention["amount"], ())) or None, "equal"


def known_gaps():
    from sampaguita.accounting.summaryGaps import read_gaps

    return {(gap["town"], gap["reportYear"], int(gap["summaryPlace"].split()[1]), abs(gap["summary"])): abs(gap["workbook"]) for gap in read_gaps()}


def build():
    from sampaguita.facts import figureStore

    gaps = known_gaps()
    with (CACHE / "pages.jsonl").open(encoding="utf8") as stream:
        mentions = list(read_mentions(json.loads(line) for line in stream))
    wanted = {(mention["town"], mention["reportYear"]) for mention in mentions}
    reports = read_cells(figureStore.load(), wanted)
    parts = part_of({town for town, _ in reports})
    ROOT.mkdir(parents=True, exist_ok=True)
    holders = {}
    with CELLS.open("w", encoding="utf8", newline="\n") as stream:
        for (town, year), cells in sorted(reports.items()):
            texts = sorted(cells)
            holders[town, year] = defaultdict(list)
            for place, text in enumerate(texts):
                for amount in cells[text]:
                    holders[town, year][amount].append(place)
            alike = {}
            groups = [alike.setdefault(frozenset(cells[text]), len(alike)) for text in texts]
            stream.write(json.dumps(dict(town=town, reportYear=year, cells=texts, groups=groups), ensure_ascii=False) + "\n")
    counts = Counter()
    with MENTIONS.open("w", encoding="utf8", newline="\n") as stream:
        for mention in mentions:
            key = mention["town"], mention["reportYear"]
            if key not in reports:
                continue
            mention["part"] = parts[mention["town"]]
            mention["label"], mention["basis"] = label(mention, holders[key], gaps)
            kind = "no label" if mention["label"] is None else f"line by {mention['basis']}"
            counts[mention["part"], kind] += 1
            stream.write(json.dumps(mention, ensure_ascii=False) + "\n")
    print("Sealed towns:", ", ".join(sorted(town for town, part in parts.items() if part == "sealed")))
    print("Setting towns:", ", ".join(sorted(town for town, part in parts.items() if part == "setting")))
    for (part, kind), count in sorted(counts.items()):
        print(f"{part:9} {kind:14} {count}")
    sizes = [len(cells) for cells in reports.values()]
    print(f"{len(reports)} reports, {sum(sizes) / len(sizes):.0f} cells each on average, {max(sizes)} at most")


def years_contradict(mention, cells):
    years = mention["years"].split()
    if not mention["label"] or mention["basis"] == "gap" or mention["count"] < 2 or mention["place"] >= len(years):
        return False
    printed = years[mention["place"]]
    for place in mention["label"]:
        _, caption, year, *_ = cells[place].split(" | ")
        if year in (printed, "year not stated") or "january" in caption or "beginning" in caption:
            return False
    return True


def read_rows(path):
    with Path(path).open(encoding="utf8") as stream:
        return [json.loads(line) for line in stream]


def load(part):
    mentions = [mention for mention in read_rows(MENTIONS) if mention["part"] == part]
    wanted = {(mention["town"], mention["reportYear"]) for mention in mentions}
    reports = {(row["town"], row["reportYear"]): row for row in read_rows(CELLS) if (row["town"], row["reportYear"]) in wanted}
    return mentions, reports
