"""Independent table reader. Preserve physical order until reconciliation."""

import json
import re
from collections import defaultdict
from decimal import Decimal

from sampaguita.core.shared import CACHE, save, scaled
from sampaguita.readers.statementColumns import LINES

TOKEN = re.compile(
    r"(?:₱|PHP|P=?)?\s*\(?\s*(?:₱|P=?)?\s*-?\s*(?:\d{1,3}(?:,\d{3})+|\d+)\.\d\d(?![\d%])(?:\s*\)(?!%))?",
    re.IGNORECASE,
)
ROW = re.compile(
    r"^(?:total\s+)?(?:(?:government|gov[’']?t\.?|gov\.)\s+)?(net assets(?:\s*/\s*equity)?|assets|liabilities|equity|income|revenues?|expenses?)\b",
    re.IGNORECASE,
)
YEARS = re.compile(r"(?<![\d.,])(20\d\d)(?![\d.,])")


def amount(token):
    return Decimal(re.sub(r"[₱PpHh=,\s()]", "", token)) * (-1 if "(" in token else 1)


def lines(words):
    bins = []
    for left, top, right, word in sorted(words, key=lambda wordBox: wordBox[1]):
        if not bins or abs(bins[-1][0] - top) > 3.5:
            bins.append((top, []))
        bins[-1][1].append((left, right, word))
    return [" ".join(word for _, _, word in sorted(group)) for _, group in bins]


STOP = re.compile(
    r"(?i)appropriation|independent auditor|audit opinion|scope of audit|audit findings|suspensions|budget execution|operational highlights"
)
END = re.compile(
    r"(?i)^(?:net (?:income|surplus|revenue)|surplus|results? of|financial (?:condition|performance)|operating surplus|appropriations)"
)


def clean(raw):
    raw = re.sub(r"(?<=\d,)\s+(?=\d{3})", "", raw)
    raw = re.sub(r"(\d\.\d)\s+(\d)(?![\d,.])", r"\1\2", raw)
    raw = re.sub(r"(\d\.)\s+(\d\d)(?![\d,.])", r"\1\2", raw)

    raw = re.sub(r"(?<![\d.,])(\d)\s+(?=\d{0,2},\d{3})", r"\1", raw)
    return re.sub(r"(\d\.\d)(?=\s|$|\))", r"\g<1>0", raw)


def parse(text, year, carry, page, reader, rejected=None):
    linesOfText = [" ".join(rawLine.split()) for rawLine in text if rawLine.strip()]
    for index, line in enumerate(linesOfText):
        if STOP.search(line):
            carry.clear()
            continue
        dates = YEARS.findall(line)
        if (
            dates
            and len(line) < 110
            and not TOKEN.search(line)
            and not re.search(r"(?i)\b(?:note|ended|as of|with comparative|during|respectively)\b", line)
        ):
            title = line
            if (
                len(dates) == 1
                and re.fullmatch(
                    r"(?i)(?:(?:particulars|description|financial position|financial performance)\s+)?(?:[cf]y\s*)?20\d\d",
                    line,
                )
                and index + 1 < len(linesOfText)
                and re.match(r"(?i)^(?:[cf]y\s*)?20\d\d\b", linesOfText[index + 1])
            ):
                dates += YEARS.findall(linesOfText[index + 1])
                title += " " + linesOfText[index + 1]
            if len(dates) == 2:
                order = (
                    ("left" if int(dates[0]) == year else "right")
                    if sorted(map(int, dates)) == [year - 1, year]
                    else "invalid"
                )
                carry.update(header=title, header_page=page, printed=order)
        match = ROW.match(line)
        if not match:
            continue
        tag = match[1].lower()
        kind = (
            "equity"
            if tag.startswith("net asset")
            else {"income": "revenue", "revenues": "revenue", "expense": "expenses"}.get(tag, tag)
        )
        raw = line
        for follow in linesOfText[index + 1 : index + 10]:
            if (
                len(TOKEN.findall(clean(raw))) >= 3
                or len(raw) > 320
                or END.match(follow)
                or STOP.search(follow)
                or (ROW.match(follow) and not re.search(r"(?i)\(include", raw))
            ):
                break
            raw += " " + follow
        if rejected is not None and carry:
            rejected.append(
                (kind, dict(page=page, reader=reader, source_line=index + 1, raw=raw, **carry))
            )
        body = clean(raw)
        spans = list(TOKEN.finditer(body))
        amounts = [token[0] for token in spans]
        if len(amounts) < 2:
            continue
        intro = TOKEN.split(body, 1)[0][match.end() :].strip()
        if re.search(r"\d", intro) or body[spans[0].end() : spans[1].start()].strip():
            continue
        if len(amounts) > 2 and body[spans[1].end() : spans[2].start()].strip():
            amounts = amounts[:2]
        if intro and not re.fullmatch(
            r"(?is)(?:[:*/%\d .\-]*|\(.*\).*|\(?includes?.*|as restated.*)", intro
        ):
            continue
        if any(("(" in amount) != (")" in amount) for amount in amounts[:2]):
            continue
        delta = (
            amount(amounts[2])
            if len(amounts) >= 3 and ("(" in amounts[2]) == (")" in amounts[2])
            else ""
        )
        if rejected is not None and carry:
            rejected.pop()
        yield (
            kind,
            dict(
                normalized=body,
                spacing_repaired=(raw != body),
                page=page,
                reader=reader,
                source_line=index + 1,
                raw=raw,
                **(carry or {"header": "", "header_page": "", "printed": "absent"}),
                left=amount(amounts[0]),
                right=amount(amounts[1]),
                change=delta,
            ),
        )


def choose(hits):
    dated = [reading for reading in hits if reading["header"]]
    options = dated or hits
    if not options:
        return {"extraction": "no pair"}
    supported = [
        reading
        for reading in options
        if reading["change"] != "" and abs(reading["left"] - reading["right"]) == abs(reading["change"])
    ]
    resolved = bool(supported and len(supported) != len(options))
    if len({reading["printed"] for reading in options}) > 1:
        return {"extraction": "reader conflict"}
    if supported:
        options = supported
    if len({(reading["left"], reading["right"]) for reading in options}) != 1:
        return {"extraction": "reader conflict"}
    headers = {reading["printed"] for reading in options}
    changes = {reading["change"] for reading in options if reading["change"] != ""}
    if len(headers) > 1 or len(changes) > 1:
        return {"extraction": "reader conflict"}
    return max(options, key=lambda reading: reading["change"] != "") | {
        "extraction": "pair",
        "selection": "exact arithmetic breaks tie" if resolved else "unique reading",
    }


def run(cache=CACHE, output=None):
    skipped = defaultdict(list)
    reports = {}
    units = {}
    carry = defaultdict(dict)
    hits = defaultdict(list)
    with (cache / "pages.jsonl").open(encoding="utf8") as stream:
        for raw in stream:
            page = json.loads(raw)
            key = page["town"], page["year"]
            reports[key] = {field: page[field] for field in ("town", "year", "file", "sha256")}
            if page["page"] <= 4 and scaled(page["text"]):
                units.setdefault(key, page["page"])
            for reader, sourceLines in (
                ("text", page["text"].splitlines()),
                ("geometry", lines(page["words"])),
            ):
                rejected = []
                for kind, candidate in parse(
                    sourceLines, page["year"], carry[key, reader], page["page"], reader, rejected
                ):
                    hits[key, kind].append(candidate)
                for kind, attempt in rejected:
                    skipped[key, kind].append(attempt)
    rows = []
    audit = []
    for key, report in reports.items():
        for line in LINES:
            found = hits[key, line]
            meta = report | {
                "line": line,
                "hits": len(found),
                "unit": ("scale unresolved on page " + str(units[key]))
                if key in units
                else "PHP assumed",
            }
            audit.extend(meta | attempt for attempt in found)
            result = choose(found)
            if not found:
                attempts = skipped[key, line]
                audit.extend(meta | attempt for attempt in attempts)
                if attempts:
                    result.update(attempts[0])
            for field in [
                "page",
                "raw",
                "header",
                "header_page",
                "printed",
                "change",
                "left",
                "right",
                "selection",
                "spacing_repaired",
            ]:
                result.setdefault(field, "")
            rows.append(meta | result)
    save("candidates", audit, folder=output)
    save("pairs", rows, folder=output)
