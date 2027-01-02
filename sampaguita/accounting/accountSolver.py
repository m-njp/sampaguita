import re
from collections import Counter, defaultdict
from itertools import product
from math import prod

from sampaguita.core.policy import load_policy
from sampaguita.core.shared import display, number
from sampaguita.model.faceStatementOntology import (
    CLASS,
    FORBIDDEN,
    ROLE,
    SECTION,
    SUBSECTION,
    account_of,
)
from sampaguita.readers.statementColumns import patterns as HIGHLIGHT_PATTERNS
from sampaguita.readers.statementScope import NOT_STATED

TOLERANCE = load_policy().tolerances["equationPesos"]
PARENTS = {
    "liabilities": ("current_liabilities", "noncurrent_liabilities"),
    "assets": ("current_assets", "noncurrent_assets"),
}
COMPONENTS = ("personnel", "mooe", "financial_expenses", "noncash_expenses")
MOST_COMBINATIONS = 20000
RANK = {"first_pass": 0, "alias": 1, "pattern": 1, "promoted": 4}
STATUS = {"first_pass": "read", "promoted": "promoted"}
TIER1 = "Proven (Exact Math)"
TIER1_UNSCOPED = "Exact Math, Scope Not Stated"
TIER2 = "High-Confidence Semantic (Decimal Cell Verified)"
BALANCE = "A = L + E"
COMPOSITION = "expense = " + " + ".join(COMPONENTS)
OPERATIONS = "revenue - expenses = surplus from operations"
PARTS = {parent: f"{parent} = {current} + {noncurrent}" for parent, (current, noncurrent) in PARENTS.items()}
CLOSING_WORDS = {"changes": "closing balance in changes in equity", "cashflow": "closing cash in cash flows"}
CLOSING = {
    link["account"]: (link["otherStatement"], f"{link['account']} = {CLOSING_WORDS[link['otherStatement']]}")
    for link in load_policy().crossLinks
    if link["tag"] == "CLOSING_MATCH"
}
PROVES = {
    BALANCE: ("assets", "liabilities", "equity"),
    "combined = A": ("assets",),
    "combined = L + E": ("liabilities", "equity"),
    OPERATIONS: ("revenue", "expense"),
    COMPOSITION: ("expense", *COMPONENTS),
    **{name: (parent, *PARENTS[parent]) for parent, name in PARTS.items()},
    **{name: (cls,) for cls, (_, name) in CLOSING.items()},
}


def proven(cls, checks):
    return any(check["holds"] and cls in PROVES.get(check["name"], ()) for check in checks)


def tier(cls, checks, scope=""):
    if not proven(cls, checks):
        return TIER2
    return TIER1_UNSCOPED if scope == NOT_STATED else TIER1


def conflict(block, row, cls):
    section, want = row["section"], SECTION.get(cls)
    if ROLE.get(cls) and ROLE[cls] != block["role"]:
        return "statement_conflict"
    if row["combined"]:
        return "combined_rejected"
    if section in FORBIDDEN.get(cls, ()) or (want and section != want and section in ("assets", "liabilities", "equity", "revenue", "expenses")):
        return "section_conflict"
    if row["subsection"] and SUBSECTION.get(cls, row["subsection"]) != row["subsection"]:
        return "subsection_conflict"
    if cls != "surplus" and any(level.get("level") == "difference" for level in row["levels"].values()):
        return "level_conflict"
    return None


def sources(row):
    if cls := account_of(row["norm"]):
        yield "alias", cls
    line = next((line for line, pattern in HIGHLIGHT_PATTERNS.items() if row["norm"] and re.fullmatch(pattern, row["norm"])), None)
    if line:
        yield "pattern", CLASS[line]


def classify(block, row):
    tried = []
    for source, cls in sources(row):
        reason = conflict(block, row, cls)
        tried.append(dict(tier=source, cls=cls, rejected=reason))
        if not reason:
            return dict(cls=cls, tier=source, tried=tried)
    return dict(cls=None, tier=None, tried=tried)


def amount_cell(row, year):
    cells = row["amounts"].get(year, {}).get("cells", [])
    return cells[0] if len(cells) == 1 else None


def value_of(cell):
    return display(number(cell))


def candidate(block, row, cls, year, source):
    cell = amount_cell(row, year)
    if cell is None:
        return None
    levels = row["levels"].get(year, {})
    return dict(
        cls=cls,
        block=block["id"],
        sheet=block["sheet"],
        row=row["id"],
        rownum=row["row"],
        cell=cell["address"],
        raw=cell["value"],
        value=value_of(cell),
        tier=source,
        caption=row["caption"],
        level=levels.get("level", ""),
        children=levels.get("children", []),
        axis=block["axes"][year]["ref"],
        formula=cell.get("formula", ""),
    )


def options(block, year, classes):
    out = defaultdict(list)
    for row in block["rows"]:
        account = row.get("account") or {}
        if account.get("cls") in classes and (found := candidate(block, row, account["cls"], year, account["tier"])):
            out[account["cls"]].append(found)
    return out


def close(first, second):
    return abs(first - second) <= TOLERANCE


def gap_of(values, whole, *parts):
    amounts = [values.get(name) for name in (whole, *parts)]
    return None if None in amounts else amounts[0] - sum(amounts[1:])


def position_checks(values, combined):
    gaps = [(BALANCE, gap_of(values, "assets", "liabilities", "equity"))]
    gaps += [(name, gap_of(values, parent, *PARENTS[parent])) for parent, name in PARTS.items()]
    for total in combined:
        printed = values | dict(combined=total)
        gaps += [("combined = A", gap_of(printed, "combined", "assets")), ("combined = L + E", gap_of(printed, "combined", "liabilities", "equity"))]
    return [(name, abs(gap) <= TOLERANCE, gap) for name, gap in gaps if gap is not None]


def performance_checks(block, year, values, rows):
    checks, revenue, expense = [], values.get("revenue"), values.get("expense")
    parts = [values[component] for component in COMPONENTS if values.get(component) is not None]
    if expense is not None and len(parts) >= 2 and close(expense, sum(parts)):
        checks.append((COMPOSITION, True, expense - sum(parts)))
    if revenue is None or expense is None:
        return checks

    def check(row):
        gap = revenue - expense - value_of(amount_cell(row, year))
        return OPERATIONS, abs(gap) <= TOLERANCE, gap

    def subtracts(row):
        level = row["levels"].get(year, {})
        return level.get("level") == "difference" and set(level.get("children", [])) == chosen

    chosen = {rows.get("revenue"), rows.get("expense")}
    tested = [check(row) for row in block["rows"] if subtracts(row)]
    if not tested and revenue != expense and None not in chosen:
        below = (check(row) for row in block["rows"] if row["row"] > max(chosen) and amount_cell(row, year))
        tested = [found for found in below if found[1]][:1]
    return checks + tested


def closing_amounts(blocks, cls, year):
    for block in blocks:
        if block.get("status") == "ok" and block["role"] == CLOSING[cls][0]:
            amounts = [amount for row in block["rows"] if (cell := amount_cell(row, year)) and (amount := value_of(cell))]
            yield from amounts[-1:]


def cross_checks(blocks, cls, year, value):
    hit = next((amount for amount in closing_amounts(blocks, cls, year) if close(amount, value)), None) if cls in CLOSING else None
    return [] if hit is None else [(CLOSING[cls][1], True, value - hit)]


def shares_a_cell(chosen):
    def repeats_child(selection):
        return selection["tier"] == "promoted" and chosen.get(selection["promoted_from"], {}).get("cell") == selection["cell"]

    cells = [(selection["sheet"], selection["cell"]) for selection in chosen.values() if not repeats_child(selection)]
    return len(set(cells)) != len(cells)


def is_backed(chosen, checks):
    names = {name for name, _, _ in checks}
    promoted = [selection for selection in chosen.values() if selection["tier"] == "promoted"]
    return all((PARTS[item["promoted_from"]] if item.get("promoted_kind") == "single_subsection" else BALANCE) in names for item in promoted)


def solve(block, year, opts, fixed):
    lines = sorted(set(opts) | set(fixed))
    choices = [[fixed[line]] if line in fixed else [*opts[line], None] for line in lines]
    required = {line for line in lines if line in fixed or any(option["tier"] != "promoted" for option in opts[line])}
    if prod(map(len, choices)) > MOST_COMBINATIONS:
        return {}, "ambiguous", []
    isPosition = block["role"] == "position"
    combined = [value_of(cell) for row in block["rows"] if row["combined"] and (cell := amount_cell(row, year))]
    scored, failures = [], []
    for pick in product(*choices):
        chosen = {line: selection for line, selection in zip(lines, pick, strict=True) if selection is not None}
        if not required <= chosen.keys() or shares_a_cell(chosen):
            continue
        values, rows = ({line: selection[name] for line, selection in chosen.items()} for name in ("value", "rownum"))
        checks = position_checks(values, combined) if isPosition else performance_checks(block, year, values, rows)
        if failed := [check for check in checks if not check[1]]:
            failures.append((-len(chosen), len(failed), failed))
        elif is_backed(chosen, checks):
            scored.append(((len(chosen), len(checks), -sum(RANK[selection["tier"]] for selection in chosen.values())), chosen, checks))
    if not scored:
        return {}, "identity_failed", min(failures, key=lambda failure: failure[:2])[2] if failures else []
    best = max(score for score, _, _ in scored)
    top = [chosen for score, chosen, _ in scored if score == best]
    checks = next(checks for score, _, checks in scored if score == best)
    picks = {line: {(chosen.get(line) or {}).get("cell") for chosen in top} for line in lines}
    if all(len(cells) == 1 for cells in picks.values()):
        return top[0], "ok", checks
    return {line: top[0][line] for line, cells in picks.items() if len(cells) == 1 and None not in cells}, "ambiguous", checks


def has_noncurrent_amount(block, year, section):
    rows = [row for row in block["rows"] if (row["section"], row["subsection"]) == (section, "noncurrent")]
    return any(number(cell) for row in rows for cell in row["amounts"].get(year, {}).get("cells", []))


def promote(block, year, opts, fixed):
    for parent, (current, noncurrent) in PARENTS.items():

        def is_known(cls):
            return bool(opts.get(cls)) or cls in fixed

        if not is_known(parent) and len(opts.get(current, [])) == 1 and not opts.get(noncurrent):
            if not has_noncurrent_amount(block, year, SECTION[parent]):
                opts[parent] = [opts[current][0] | dict(cls=parent, tier="promoted", promoted_from=current)]
        if is_known(noncurrent) or not is_known(parent) or not is_known(current):
            continue
        taken = {option["row"] for cls in (parent, current) for option in [*opts.get(cls, []), *([fixed[cls]] if cls in fixed else [])]}
        rows = [
            row
            for row in block["rows"]
            if row["id"] not in taken
            and not row["combined"]
            and (row["section"], row["subsection"]) == (SECTION[parent], "noncurrent")
            and (cell := amount_cell(row, year))
            and value_of(cell) != 0
        ]
        if len(rows) == 1:
            found = candidate(block, rows[0], noncurrent, year, "promoted")
            opts[noncurrent] = [found | dict(promoted_from=parent, promoted_kind="single_subsection")]


def prefer_totals(opts):
    for cls, found in opts.items():
        if len(found) > 1 and len({option["value"] for option in found}) == 1:
            enclosing = [option for option in found if {other["rownum"] for other in found if other is not option} <= set(option["children"])]
            opts[cls] = enclosing if len(enclosing) == 1 else found


def fixed_for(block, year, baseline):
    return {
        cls: candidate(block, row, cls, year, "first_pass")
        for cls, answer in baseline.items()
        if answer and answer.get("sheet") == block["sheet"]
        for row in block["rows"]
        if (cell := amount_cell(row, year)) and cell["address"] == answer["cell"]
    }


def attempts_at(rows, cls):
    return [(row, attempt) for row in rows for attempt in (row.get("account") or {}).get("tried", []) if attempt["cls"] == cls]


def proposals(blocks, cls):
    return [
        dict(row=row["id"], caption=row["caption"], tier=attempt["tier"], rejected=attempt["rejected"] or "not chosen by the joint solve")
        for row, attempt in attempts_at([row for block in blocks for row in block["rows"]], cls)
    ]


def settled(blocks, cls, year, reread, block, pick, checks):
    checks = [*checks, *cross_checks(blocks, cls, year, pick["value"])]
    named = [dict(name=name, holds=holds, residual=str(residual)) for name, holds, residual in checks]
    source = reread(pick["sheet"], pick["cell"])
    isSame = source is not None and display(source) == pick["value"]
    return pick | dict(
        status=STATUS.get(pick["tier"], "semantic"),
        evidence=tier(cls, named, block.get("scope", "")),
        checked=isSame,
        source=str(source),
        checks=named,
        reason="" if isSame else "reread_mismatch",
        value=str(pick["value"]),
        children=[int(child) for child in pick["children"]],
        cell=pick["cell"] if isSame else "",
    )


def assign(blocks, year, baseline, classes, reread):
    wanted = set(classes).union(*PARENTS.values())
    solved = []
    for block in blocks:
        if block.get("status") != "ok" or block["role"] not in ("position", "performance"):
            continue
        opts, fixed = options(block, year, wanted), fixed_for(block, year, baseline)
        prefer_totals(opts)
        promote(block, year, opts, fixed)
        solved.append((block, *solve(block, year, {cls: found for cls, found in opts.items() if cls in classes}, fixed)))
    out = {}
    for cls in classes:
        found = [(block, chosen[cls], checks) for block, chosen, _, checks in solved if cls in chosen]
        if len(found) == 1:
            out[cls] = settled(blocks, cls, year, reread, *found[0])
            continue
        failed = {block["id"]: status for block, chosen, status, _ in solved if status != "ok" and cls not in chosen}
        isSame = len({pick["value"] for _, pick, _ in found}) == 1
        reason = explain(blocks, cls, year, failed) if not found else "ambiguous" if isSame else "sheets_disagree"
        out[cls] = dict(reason=reason, cell="", proposals=proposals(blocks, cls))
        if reason == "identity_failed":
            out[cls]["failed_equations"] = [
                dict(name=name, residual=str(residual))
                for block, _, status, checks in solved
                if status == "identity_failed" and block["role"] == ROLE[cls]
                for name, _, residual in checks
            ]
    return out


def explain(blocks, cls, year, failed):
    mine = [block for block in blocks if block["role"] == ROLE[cls]]
    readable = [block for block in mine if block.get("status") == "ok"]
    if not readable:
        return (Counter(block.get("status") for block in mine).most_common(1)[0][0] if mine else "") or "no_statement"
    if any(block["id"] in failed for block in readable):
        return "identity_failed" if all(failed.get(block["id"]) == "identity_failed" for block in readable) else "ambiguous"
    rows = [row for block in readable for row in block["rows"]]
    amounts = [row["amounts"].get(year, {}) for row in rows if (row.get("account") or {}).get("cls") == cls]
    if any(amount.get("uncached") for amount in amounts):
        return "uncached_formula"
    if any(len(amount.get("cells", [])) > 1 for amount in amounts):
        return "ambiguous"
    if amounts:
        return "no_amount"
    rejected = Counter(attempt["rejected"] for _, attempt in attempts_at(rows, cls))
    return rejected.most_common(1)[0][0] if rejected else "no_candidate"
