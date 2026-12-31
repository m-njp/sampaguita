"""Search the PDF text without treating an amount match as a causal explanation."""

import re
from collections import defaultdict
from decimal import Decimal

MONEY = re.compile(
    r"(?<![\d,.])(\d{1,3}(?:,\s*\d{3})+|\d+)(?:\.\s*(\d{1,2}))?(?!\d|[.,]\d)(?:\s*(million|billion|thousand)\b)?",
    re.IGNORECASE,
)
SCALE = {"": 1, "thousand": 1000, "million": 1000000, "billion": 1000000000}
CORRECTION = re.compile(
    r"\b(?:restat\w*|errat\w*|recast\w*|typograph\w*|clerical error|retrospect\w*|transpos\w*|"
    r"as (?:adjusted|revised|corrected)|(?:originally|previously) (?:reported|stated)|"
    r"(?:prior|previous)[\s-]+(?:period|years?)[\s'’\-]*(?:adjust\w*|error\w*|correct\w*|revis\w*)|"
    r"(?:correct\w*|adjust\w*|revis\w*|reclassif\w*) (?:the )?(?:comparative|previous|prior|beginning|opening)|"
    r"comparative (?:balances?|amounts?|data|figures?).{0,65}?(?:revis\w*|adjust\w*|correct\w*|changed))\b",
    re.IGNORECASE,
)
CAPTION = re.compile(r"comparative (?:figures?|data) (?:for|of) [^\d]{0,22}(\d{4})", re.IGNORECASE)
AMOUNT = r"(?:[₱P]\s*)?(\(?\s*(?:[₱P]\s*)?(?:\d{1,3}(?:,\s*\d{3})+|\d+)\.\d{2}\)?)"
NET = re.compile(
    r"\b(?:Net Income|Surplus\s*\(Deficit\))\s+" + AMOUNT + r"\s+" + AMOUNT + r"(?![\d%])", re.IGNORECASE
)


def clean(text):
    return " ".join(text.replace("\x02", "-").replace("\xad", "-").split())


def signed(token):
    if token.startswith("(") != token.endswith(")"):
        return None
    return Decimal(re.sub(r"[(),₱Pp\s]", "", token)) * (-1 if token.startswith("(") else 1)


def net_checks(reports, tables):
    for key, pages in reports.items():
        income = tables[key]["revenue"]
        expense = tables[key]["expenses"]
        if (
            not expense["page"]
            or expense["printed"] not in ("left", "right")
            or expense["printed"] != income["printed"]
        ):
            continue
        hits = [
            (page, netMatch)
            for page, text in pages.items()
            if int(expense["page"]) <= page <= int(expense["page"]) + 1
            for netMatch in NET.finditer(text)
        ]
        if len(hits) != 1:
            continue
        page, match = hits[0]
        pair = [signed(token) for token in match.groups()]
        if None in pair:
            continue
        if expense["printed"] == "right":
            pair.reverse()
        for side, value in zip(("current", "prior"), pair, strict=True):
            if not (income[side] and expense[side]):
                continue
            computed = Decimal(income[side]) - Decimal(expense[side])
            yield {
                "town": key[0],
                "year": key[1],
                "side": side,
                "file": expense["file"],
                "page": page,
                "raw": match[0],
                "income": income[side],
                "expense": expense[side],
                "printed": value,
                "computed": computed,
                "residual": computed - value,
            }


def amounts(text):
    for match in MONEY.finditer(text):
        scale = SCALE[(match[3] or "").lower()]
        if (
            not match[2]
            and scale == 1
            and "," not in match[1]
            and not text[max(0, match.start() - 2) : match.start()].strip().endswith(("P", "₱"))
        ):
            continue
        whole = re.sub(r"[,\s]", "", match[1])
        value = Decimal(whole + "." + (match[2] or "0")) * scale
        if value:
            yield match, value


def passage(details, text, kind, match, ids="", amount=""):
    return {
        **details,
        "kind": kind,
        "ids": ids,
        "amount": amount,
        "excerpt": text[max(0, match.start() - 110) : match.end() + 170],
    }


def search(reports, tables, revisions, nets):
    byAmount = defaultdict(list)
    residuals = {(net["town"], net["year"], abs(net["residual"])) for net in nets if net["residual"]}
    for row in revisions:
        town, year = row["town"], row["year"]
        byAmount[town, abs(row["delta"])].append(row)
    for (town, year), pages in reports.items():
        for page, text in pages.items():
            details = {
                "town": town,
                "year": year,
                "page": page,
                "file": tables[town, year]["assets"]["file"],
            }
            for match in CORRECTION.finditer(text):
                yield passage(details, text, "wording", match)
            for match in CAPTION.finditer(text):
                if int(match[1]) != year - 1:
                    yield passage(details, text, "caption", match)
            for match, amount in amounts(text):
                if (town, year, amount) in residuals:
                    yield passage(details, text, "net residual", match, "", amount)
                ids = [row["id"] for row in byAmount.get((town, amount), ()) if row["year"] - 1 <= year]
                if ids:
                    yield passage(details, text, "amount", match, " | ".join(ids), amount)
