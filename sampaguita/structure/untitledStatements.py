"""Sheets without a statement title: what they are, when their own totals prove it.

A sheet is a financial position when its assets equal its liabilities and equity, and a financial performance when its
revenue less its expenses is a printed result. Lines alone prove nothing. When two sheets fit, they may cover different
funds, so neither is used.
"""

import re
from collections import defaultdict

from sampaguita.core.shared import display, number
from sampaguita.structure.statementCascade import COMBINED, TOLERANCE

LINES = dict(
    assets=re.compile(r"(?:grand )?total assets"),
    liabilities=re.compile(r"total liabilities"),
    equity=re.compile(r"(?:total )?(?:net assets(?: equity)?|(?:government |shareholders |stockholders )?equity)"),
    both=COMBINED,
    revenue=re.compile(r"total (?:operating )?(?:revenues?|income)|(?:net )?sales|net sales"),
    expenses=re.compile(r"total (?:current )?(?:operating )?expen(?:ses|ditures)|(?:current )?operating expenses"),
)


def amounts(block, year):
    """(printed line, amount) of every row with one readable amount for the year."""
    for row in block["rows"]:
        cells = row["amounts"].get(year, {}).get("cells", [])
        if len(cells) == 1 and (value := number(cells[0])) is not None:
            yield row["norm"] or "", display(value)


def proved_role(block, year):
    """position, performance or None, from one column of amounts."""
    printed = list(amounts(block, year))
    found = defaultdict(set)
    for line, amount in printed:
        for name, pattern in LINES.items():
            if amount and pattern.fullmatch(line):
                found[name].add(amount)

    def same(one, other):
        return abs(one - other) <= TOLERANCE

    sums = found["both"] | {owed + own for owed in found["liabilities"] for own in found["equity"]}
    if any(same(owned, total) for owned in found["assets"] for total in sums):
        return "position"
    results = {abs(earned - abs(spent)) for earned in found["revenue"] for spent in found["expenses"]}
    others = [abs(amount) for line, amount in printed if not LINES["revenue"].fullmatch(line) and not LINES["expenses"].fullmatch(line)]
    if any(result and same(result, other) for result in results for other in others):
        return "performance"
    return None


def settle(blocks):
    """Give sheets without a title the role their totals prove. Returns the names of those sheets by role."""
    titled = {block["role"] for block in blocks if block.get("status") == "ok"}
    fitting = defaultdict(list)
    for block in blocks:
        if block["role"] != "other" or block.get("status") != "ok":
            continue
        proved = {proved_role(block, year) for year, axis in block["axes"].items() if axis["columns"]} - {None}
        if len(proved) == 1:
            fitting[proved.pop()].append(block)
    out = {}
    for role, found in fitting.items():
        if role not in titled and len(found) == 1:
            found[0]["role"], found[0]["untitled"] = role, True
            out[found[0]["sheet"]] = role
    return out
