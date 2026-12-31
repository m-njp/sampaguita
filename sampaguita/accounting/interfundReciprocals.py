"""Compare reported interfund receivables and payables."""

import re
from decimal import Decimal

from .fundColumns import CONSOLIDATED, FUNDS, readings, resolve

TOLERANCE = Decimal("0.05")
ACCOUNTS = {
    "due_from": (r"\bdue (?:from|fom) other funds?\b", r"\b1[- ]03[- ]04[- ]050\b"),
    "due_to": (r"\bdue to other funds?\b", r"\b2[- ]03[- ]01[- ]010\b"),
}


def account(title, label):
    if "performance" in title:
        return None
    names = {role for role, (pattern, _) in ACCOUNTS.items() if re.search(pattern, label)}
    codes = {role for role, (_, code) in ACCOUNTS.items() if re.search(code, label)}
    if len(names | codes) != 1:
        return None
    role = next(iter(names | codes))
    if names or re.fullmatch(ACCOUNTS[role][1] + r"(?: (?:p|₱))*", label):
        return role
    return None


def compare(town, year, fund, values, evidence, basis, gaps):
    residual = None
    if "CONFLICT" in gaps.values():
        status = "CONFLICT"
    elif None in values.values():
        status = "INCOMPLETE"
    else:
        residual = values["due_from"] - values["due_to"]
        if abs(residual) > TOLERANCE:
            status = "IMBALANCE" if fund == CONSOLIDATED else "NET_POSITION"
        else:
            status = "WITHIN_TOLERANCE"
        if basis == "reported_lines" and gaps:
            status = "PARTIAL_" + status
    return {
        "town": town,
        "year": year,
        "fund": fund,
        **values,
        "residual": residual,
        "status": status,
        "basis": basis,
        "gaps": gaps,
        "evidence": evidence,
    }


def reconcile(sheets):
    for (town, year), evidence in sorted(readings(sheets, account).items()):
        totals = {role: [] for role in ACCOUNTS}
        gaps = {}
        for fund in FUNDS:
            sources = [item for item in evidence if item["fund"] == fund]
            cells = {role: resolve(sources, fund, role) for role in ACCOUNTS}
            missing = {f"{fund}.{role}": state for role, (cellValue, state) in cells.items() if cellValue is None}
            gaps.update(missing)
            values = {role: amount for role, (amount, _) in cells.items()}
            for role, value in values.items():
                if value is not None:
                    totals[role].append(value)
            if sources:
                yield compare(town, year, fund, values, sources, "fund", missing)

        direct = [item for item in evidence if item["fund"] == CONSOLIDATED]
        cells = {role: resolve(direct, CONSOLIDATED, role) for role in ACCOUNTS}
        complete = all(value is not None for value, _ in cells.values())
        conflicting = any(state == "CONFLICT" for _, state in cells.values())
        if direct and (complete or conflicting or not all(totals.values())):
            values = {role: amount for role, (amount, _) in cells.items()}
            missing = {role: state for role, (cellValue, state) in cells.items() if cellValue is None}
            yield compare(town, year, CONSOLIDATED, values, direct, "published", missing)
        else:
            values = {role: sum(items) if items else None for role, items in totals.items()}
            sources = [item for item in evidence if item["fund"] in FUNDS]
            yield compare(town, year, CONSOLIDATED, values, sources, "reported_lines", gaps)
