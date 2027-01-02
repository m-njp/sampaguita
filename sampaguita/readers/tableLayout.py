import re
from collections import defaultdict
from decimal import Decimal

from sampaguita.core.shared import scaled
from sampaguita.readers.statementColumns import LINES

TOKEN = re.compile(
    r"(?:₱|PHP|P=?)?\s*\(?\s*(?:₱|P=?)?\s*-?\s*(?:\d{1,3}(?:,\d{3})+|\d+)\.\d\d(?![\d%])(?:\s*\)(?!%))?",
    re.IGNORECASE,
)
ROW = re.compile(
    r"^(?:total\s+)?(?:(?:government|gov[’']?t\.?|gov\.)\s+)?(net assets(?:\s*/\s*equity)?|assets|liabilities|equity|income|revenues?|expenses?)\b",
    re.IGNORECASE,
)
KINDS = {"net assets": "equity", "income": "revenue", "revenues": "revenue", "expense": "expenses"}
YEARS = re.compile(r"(?<![\d.,])(20\d\d)(?![\d.,])")
ONE_YEAR = re.compile(r"(?i)(?:(?:particulars|description|financial position|financial performance)\s+)?(?:[cf]y\s*)?20\d\d")
NEXT_YEAR = re.compile(r"(?i)^(?:[cf]y\s*)?20\d\d\b")
NOT_HEADING = re.compile(r"(?i)\b(?:note|ended|as of|with comparative|during|respectively)\b")
INTRO = re.compile(r"(?is)(?:[:*/%\d .\-]*|\(.*\).*|\(?includes?.*|as restated.*)")
STOP = re.compile(
    r"(?i)appropriation|independent auditor|audit opinion|scope of audit|audit findings|suspensions|budget execution|operational highlights"
)
END = re.compile(
    r"(?i)^(?:net (?:income|surplus|revenue)|surplus|results? of|financial (?:condition|performance)|operating surplus|appropriations)"
)
SPACING = (
    (r"(?<=\d,)\s+(?=\d{3})", ""),
    (r"(\d\.\d)\s+(\d)(?![\d,.])", r"\1\2"),
    (r"(\d\.)\s+(\d\d)(?![\d,.])", r"\1\2"),
    (r"(?<![\d.,])(\d)\s+(?=\d{0,2},\d{3})", r"\1"),
    (r"(\d\.\d)(?=\s|$|\))", r"\g<1>0"),
)
FIELDS = ("page", "raw", "header", "header_page", "printed", "change", "left", "right", "selection", "spacing_repaired")


def amount(token):
    return Decimal(re.sub(r"[₱PpHh=,\s()]", "", token)) * (-1 if "(" in token else 1)


def lines(words):
    bins = []
    for left, top, right, word in sorted(words, key=lambda box: box[1]):
        if not bins or abs(bins[-1][0] - top) > 3.5:
            bins.append((top, []))
        bins[-1][1].append((left, right, word))
    return [" ".join(word for _, _, word in sorted(group)) for _, group in bins]


def clean(raw):
    for pattern, replacement in SPACING:
        raw = re.sub(pattern, replacement, raw)
    return raw


def heading_of(line, following, year):
    dates = YEARS.findall(line)
    if not dates or len(line) >= 110 or TOKEN.search(line) or NOT_HEADING.search(line):
        return None
    if len(dates) == 1 and ONE_YEAR.fullmatch(line) and NEXT_YEAR.match(following):
        dates += YEARS.findall(following)
        line += " " + following
    if len(dates) != 2:
        return None
    isPair = sorted(map(int, dates)) == [year - 1, year]
    return dict(header=line, printed="invalid" if not isPair else "left" if int(dates[0]) == year else "right")


def joined_row(line, following):
    for after in following:
        startsRow = ROW.match(after) and not re.search(r"(?i)\(include", line)
        if len(TOKEN.findall(clean(line))) >= 3 or len(line) > 320 or END.match(after) or STOP.search(after) or startsRow:
            break
        line += " " + after
    return line


def figures_in(body, start):
    spans = list(TOKEN.finditer(body))
    if len(spans) < 2:
        return None
    gaps = [body[left.end() : right.start()].strip() for left, right in zip(spans, spans[1:], strict=False)]
    intro = body[start : spans[0].start()].strip()
    isOpen = [("(" in span[0]) != (")" in span[0]) for span in spans]
    if gaps[0] or re.search(r"\d", intro) or (intro and not INTRO.fullmatch(intro)) or any(isOpen[:2]):
        return None
    hasChange = len(spans) > 2 and not gaps[1] and not isOpen[2]
    return dict(left=amount(spans[0][0]), right=amount(spans[1][0]), change=amount(spans[2][0]) if hasChange else "")


def parse(text, year, carry, page, reader, rejected=None):
    textLines = [" ".join(line.split()) for line in text if line.strip()]
    for number, line in enumerate(textLines, 1):
        if STOP.search(line):
            carry.clear()
            continue
        following = textLines[number : number + 9]
        if heading := heading_of(line, (following or [""])[0], year):
            carry.update(heading, header_page=page)
        match = ROW.match(line)
        if not match:
            continue
        tag = match[1].lower()
        kind = "equity" if tag.startswith("net asset") else KINDS.get(tag, tag)
        raw = joined_row(line, following)
        body, reading = clean(raw), dict(page=page, reader=reader, source_line=number, raw=raw)
        if figures := figures_in(body, match.end()):
            printed = carry or dict(header="", header_page="", printed="absent")
            yield kind, dict(normalized=body, spacing_repaired=raw != body) | reading | printed | figures
        elif rejected is not None and carry:
            rejected.append((kind, reading | carry))


def choose(hits):
    options = [reading for reading in hits if reading["header"]] or hits
    if not options:
        return {"extraction": "no pair"}
    supported = [
        reading for reading in options if reading["change"] != "" and abs(reading["left"] - reading["right"]) == abs(reading["change"])
    ]
    kept = supported or options
    sides = {reading["printed"] for reading in options}
    pairs = {(reading["left"], reading["right"]) for reading in kept}
    changes = {reading["change"] for reading in kept if reading["change"] != ""}
    if max(len(sides), len(pairs), len(changes)) > 1:
        return {"extraction": "reader conflict"}
    selection = "exact arithmetic breaks tie" if supported and len(supported) != len(options) else "unique reading"
    return max(kept, key=lambda reading: reading["change"] != "") | {"extraction": "pair", "selection": selection}


def read_pairs(pages):
    reports, units, carry = {}, {}, defaultdict(dict)
    hits, skipped = defaultdict(list), defaultdict(list)
    for page in pages:
        key = page["town"], page["year"]
        reports[key] = {field: page[field] for field in ("town", "year", "file", "sha256")}
        if page["page"] <= 4 and scaled(page["text"]):
            units.setdefault(key, page["page"])
        for reader, text in (("text", page["text"].splitlines()), ("geometry", lines(page["words"]))):
            rejected = []
            for kind, reading in parse(text, page["year"], carry[key, reader], page["page"], reader, rejected):
                hits[key, kind].append(reading)
            for kind, attempt in rejected:
                skipped[key, kind].append(attempt)
    rows = []
    for key, report in reports.items():
        unit = f"scale unresolved on page {units[key]}" if key in units else "PHP assumed"
        for line in LINES:
            found = hits[key, line]
            attempt = skipped[key, line][0] if skipped[key, line] and not found else {}
            about = report | dict(line=line, hits=len(found), unit=unit)
            rows.append(about | dict.fromkeys(FIELDS, "") | choose(found) | attempt)
    columns = dict.fromkeys(name for row in rows for name in row)
    return [{name: str(row.get(name, "")) for name in columns} for row in rows]
