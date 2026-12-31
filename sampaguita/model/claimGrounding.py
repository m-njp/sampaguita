"""Deterministic grounding of the explainer's claims (pure Python, no model)."""

import json
import re
from decimal import Decimal

from sampaguita.pdfReview.narrativeSearch import amounts, clean

FUNDS = ("GF", "SEF", "TF", "CONSOLIDATED", "UNKNOWN")
ACCOUNTS = (
    "due_from_funds",
    "due_to_funds",
    "drrmf",
    "trust_liabilities",
    "transfers",
    "cash",
    "receivables",
    "inventories",
    "ppe",
    "payables",
    "revenue",
    "expenses",
    "equity",
    "other",
)
TERMS = {
    "due_from_funds": (r"due\s+from", r"inter-?\s*fund", r"reciprocal"),
    "due_to_funds": (r"due\s+to\s+(?:other\s+)?funds?", r"inter-?\s*fund", r"reciprocal"),
    "drrmf": (r"drrm", r"disaster\s+risk", r"calamity"),
    "trust_liabilities": (r"trust\s+liabilit", r"trust\s+fund", r"guarant"),
    "transfers": (r"transfer", r"subsid"),
    "cash": (r"\bcash\b", r"\bbank", r"collecting\s+officer", r"disbursing\s+officer"),
    "receivables": (r"receivable", r"\badvances\b"),
    "inventories": (r"inventor", r"supplies"),
    "ppe": (r"property,?\s+plant", r"\bppe\b", r"equipment"),
    "payables": (r"payable",),
    "revenue": (r"revenue", r"collection", r"\btax", r"income"),
    "expenses": (r"expense", r"expenditure", r"disbursement"),
    "equity": (r"equity", r"surplus", r"deficit", r"prior\s+period"),
    "other": (),
}
MATCH = {
    "reciprocal": ("due_from_funds", "due_to_funds"),
    "drrmf": ("drrmf", "transfers", "trust_liabilities"),
}
OPERANDS = {
    "due_from": ("due_from_funds", "due_to_funds"),
    "due_to": ("due_from_funds", "due_to_funds"),
    "sender": ("drrmf", "transfers", "trust_liabilities"),
    "closing": ("drrmf", "transfers", "trust_liabilities"),
    "original_mooe": ("expenses",),
    "prior_mooe": ("expenses",),
    "original_expenses": ("expenses",),
    "prior_expenses": ("expenses",),
}
CONFIDENCE = ("low", "medium", "high")
FIELDS = {
    "cause": str,
    "fund": str,
    "account": str,
    "page": int,
    "quote": str,
    "amount": (str, type(None)),
    "confidence": str,
}
QUOTE = (20, 600)


def parse(text):
    tail = text.split("</think>")[-1]
    start, end = tail.find("{"), tail.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        return json.loads(tail[start : end + 1])
    except json.JSONDecodeError:
        return None


def schema(link):
    if not isinstance(link, dict) or set(link) != set(FIELDS):
        return "schema: fields"
    for fieldName, fieldType in FIELDS.items():
        if not isinstance(link[fieldName], fieldType) or isinstance(link[fieldName], bool):
            return f"schema: {fieldName} type"
    if (
        link["fund"] not in FUNDS
        or link["account"] not in ACCOUNTS
        or link["confidence"] not in CONFIDENCE
    ):
        return "schema: enumerated value"
    if not (QUOTE[0] <= len(link["quote"]) <= QUOTE[1]) or not link["cause"].strip():
        return "schema: length"
    return None


def values(text):
    return {value for _, value in amounts(text)}


def money(text):
    found = values(text)
    if not found:
        bare = re.fullmatch(r"\s*[₱P]?\s*\(?\s*([\d,]+(?:\.\d{1,2})?)\s*\)?\s*", text or "")
        if bare:
            found = {Decimal(bare[1].replace(",", ""))}
    return found


def allowed_accounts(kind, operands=()):
    out = set(MATCH.get(kind, ()))
    for operand in operands:
        out |= set(OPERANDS.get(operand, ()))
    return out


def ground(link, pages, workbook, accounts=None):
    reason = schema(link)
    if reason:
        return None, reason
    if accounts is not None and link["account"] not in accounts:
        return None, "account does not match the discrepancy"
    if link["page"] not in pages:
        return None, "page not shown"
    page = clean(pages[link["page"]])
    quote = clean(link["quote"])
    if quote not in page:
        return None, "quote not on page"
    printed = values(page)
    if not values(quote) <= printed:
        return None, "quote amount not on page"
    matched = False
    if link["amount"] is not None:
        got = money(link["amount"])
        if len(got) != 1 or not got <= printed:
            return None, "amount not on page"
        if not got <= values(quote) | money(quote):
            return None, "amount not in quote"
        matched = next(iter(got)).copy_abs().quantize(Decimal("0.01")) in workbook
    if not any(re.search(term, quote, flags=re.I) for term in TERMS[link["account"]]):
        return None, "account not named in quote"
    return dict(link, quote=quote, matched=matched, label="advisory"), None


def ground_all(output, pages, workbook, accounts=None):
    parsed = parse(output)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("links"), list):
        return [], ["schema: no links object"], False
    published, dropped = [], []
    for link in parsed["links"]:
        record, why = ground(link, pages, workbook, accounts)
        if record:
            published.append(record)
        else:
            dropped.append(why)
    return published, dropped, True
