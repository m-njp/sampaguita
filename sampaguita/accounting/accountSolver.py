"""Cascade steps 5 and 6 of Sampaguita 2.5P: account classes, then a jointly verified assignment."""

import re
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import product

from sampaguita.core.shared import display, number
from sampaguita.model.faceStatementOntology import (
    CLASS,
    EXPANDED,
    FORBIDDEN,
    HIGHLIGHTS,
    LOOKUP,
    PERFORMANCE,
    POSITION,
    ROLE,
    SECTION,
    SUBSECTION,
)
from sampaguita.readers.statementColumns import patterns as HIGHLIGHT_PATTERNS
from sampaguita.readers.statementScope import NOT_STATED

TOLERANCE = Decimal("0.05")
LINE = {line: accountClass for accountClass, line in CLASS.items()}
PARENTS = {
    "liabilities": ("current_liabilities", "noncurrent_liabilities"),
    "assets": ("current_assets", "noncurrent_assets"),
}
COMPONENTS = ("personnel", "mooe", "financial_expenses", "noncash_expenses")
RANK = {"first_pass": 0, "alias": 1, "pattern": 1, "consensus": 2, "head": 3, "model": 3, "promoted": 4}
OPTIONAL = ("promoted", "head", "model")
LEARNED = ("consensus", "head", "model")
TIER1 = "Proven (Exact Math)"
TIER1_UNSCOPED = "Exact Math, Scope Not Stated"
TIER2 = "High-Confidence Semantic (Decimal Cell Verified)"
COMPOSITION = "expense = personnel + mooe + financial_expenses + noncash_expenses"
PROVES = {
    "A = L + E": ("assets", "liabilities", "equity"),
    "combined = A": ("assets",),
    "combined = L + E": ("liabilities", "equity"),
    "liabilities = current_liabilities + noncurrent_liabilities": (
        "liabilities",
        "current_liabilities",
        "noncurrent_liabilities",
    ),
    "assets = current_assets + noncurrent_assets": ("assets", "current_assets", "noncurrent_assets"),
    "revenue - expenses = surplus from operations": ("revenue", "expense"),
    COMPOSITION: ("expense",) + COMPONENTS,
}
CROSS = {
    "equity": (
        "changes",
        "equity = closing balance in changes in equity",
        re.compile(
            r"(?:restated )?balance,? (?:at|as of) (?:december|dec) 31(?: 20\d\d)?|"
            r"balance,? (?:at )?(?:the )?end of (?:the )?(?:year|period)|ending balance"
        ),
    ),
    "cash": (
        "cashflow",
        "cash = closing cash in cash flows",
        re.compile(
            r"cash(?: and cash equivalents)?,?(?: balance)?,? (?:at |as of )?(?:the )?"
            r"(?:end of (?:the )?(?:year|period)|(?:december|dec) 31(?: 20\d\d)?)"
        ),
    ),
}
PROVES |= {name: (cls,) for cls, (_, name, _) in CROSS.items()}
__all__ = ["EXPANDED", "HIGHLIGHTS", "PERFORMANCE", "POSITION", "LOOKUP"]


def proven(cls, checks):
    return any(check["holds"] and cls in PROVES.get(check["name"], ()) for check in checks)


def tier(cls, checks, scope=""):
    if not proven(cls, checks):
        return TIER2
    return TIER1_UNSCOPED if scope == NOT_STATED else TIER1


def consensus(votes, quorum=3):
    counts = Counter(vote for vote in votes if vote)
    return next((candidate for candidate, count in counts.most_common() if count >= quorum), None)


def conflict(block, row, cls):
    if ROLE.get(cls) and ROLE[cls] != block["role"]:
        return "statement_conflict"
    if row["combined"]:
        return "combined_rejected"
    want = SECTION.get(cls)
    if want and row["section"] in ("assets", "liabilities", "equity", "revenue", "expenses"):
        if row["section"] != want:
            return "section_conflict"
    if row["section"] in FORBIDDEN.get(cls, ()):
        return "section_conflict"
    if row["subsection"] and SUBSECTION.get(cls, row["subsection"]) != row["subsection"]:
        return "subsection_conflict"
    if cls != "surplus" and any(level.get("level") == "difference" for level in row["levels"].values()):
        return "level_conflict"
    return None


def sources(row, frozen, learned, tiers):
    if "alias" in tiers and (cls := LOOKUP.get(row["norm"])):
        yield "alias", cls
    if "pattern" in tiers:
        for line, answer in HIGHLIGHT_PATTERNS.items():
            if row["norm"] and re.fullmatch(answer, row["norm"]):
                yield "pattern", CLASS[line]
                break
    if "consensus" in tiers and frozen is not None:
        if cls := frozen.get(row.get("key")):
            yield "consensus", cls
    for name in ("head", "model"):
        if name in tiers and learned and name in learned:
            if cls := learned[name](row):
                yield name, cls


def classify(block, row, frozen=None, learned=None, tiers=("alias", "pattern", "model"), vetoes=True):
    tried = []
    for source, cls in sources(row, frozen, learned, tiers):
        reason = (
            conflict(block, row, cls)
            if vetoes
            else ("statement_conflict" if ROLE.get(cls) and ROLE[cls] != block["role"] else None)
        )
        tried.append(dict(tier=source, cls=cls, rejected=reason))
        if not reason:
            return dict(cls=cls, tier=source, tried=tried)
    return dict(cls=None, tier=None, tried=tried)


def candidate(block, row, cls, year, source):
    amount = row["amounts"].get(year)
    if not amount or len(amount["cells"]) != 1:
        return None
    cell = amount["cells"][0]
    levels = row["levels"].get(year, {})
    return dict(
        cls=cls,
        block=block["id"],
        sheet=block["sheet"],
        row=row["id"],
        rownum=row["row"],
        cell=cell["address"],
        raw=cell["value"],
        value=display(number(cell)),
        tier=source,
        caption=row["caption"],
        level=levels.get("level", ""),
        children=levels.get("children", []),
        axis=block["axes"][year]["ref"],
        formula=cell.get("formula", ""),
        p=(row.get("model") or row.get("head") or {}).get("p"),
    )


def options(block, year, classes):
    out = defaultdict(list)
    for row in block["rows"]:
        account = row.get("account") or {}
        if account.get("cls") in classes:
            if foundCandidate := candidate(block, row, account["cls"], year, account["tier"]):
                out[account["cls"]].append(foundCandidate)
    return out


def close(first, second):
    return abs(first - second) <= TOLERANCE


def nonzero_section(block, year, section, sub):
    return any(
        row["section"] == section
        and row["subsection"] == sub
        and any(number(cell) for cell in row["amounts"].get(year, {}).get("cells", []))
        for row in block["rows"]
    )


def combined_values(block, year):
    return [
        display(number(row["amounts"][year]["cells"][0]))
        for row in block["rows"]
        if row["combined"] and len(row["amounts"].get(year, {}).get("cells", [])) == 1
    ]


def position_checks(values, combined):
    assets, liab, equity = values.get("assets"), values.get("liabilities"), values.get("equity")
    checks = []
    if assets is not None and liab is not None and equity is not None:
        checks.append(("A = L + E", close(assets, liab + equity), assets - liab - equity))
    for parent, (currentClass, noncurrentClass) in PARENTS.items():
        parentValue, currentValue, noncurrentValue = values.get(parent), values.get(currentClass), values.get(noncurrentClass)
        if parentValue is not None and currentValue is not None and noncurrentValue is not None:
            checks.append((f"{parent} = {currentClass} + {noncurrentClass}", close(parentValue, currentValue + noncurrentValue), parentValue - currentValue - noncurrentValue))
    for currentValue in combined:
        if assets is not None:
            checks.append(("combined = A", close(currentValue, assets), currentValue - assets))
        if liab is not None and equity is not None:
            checks.append(("combined = L + E", close(currentValue, liab + equity), currentValue - liab - equity))
    return checks


SURPLUS = re.compile(r"(?:net )?(?:surplus|deficit|excess|income)\b.*\boperations?\b.*")


def performance_checks(block, year, values, rows):
    checks = []
    expense = values.get("expense")
    parts = [values[component] for component in COMPONENTS if values.get(component) is not None]
    if expense is not None and len(parts) >= 2 and close(expense, sum(parts)):
        checks.append((COMPOSITION, True, expense - sum(parts)))
    revenue = values.get("revenue")
    if revenue is None or expense is None:
        return checks
    chosen = {rows.get("revenue"), rows.get("expense")}
    name = "revenue - expenses = surplus from operations"
    tested = []
    for row in block["rows"]:
        levels = row["levels"].get(year, {})
        if levels.get("level") == "difference" and set(levels.get("children", [])) == chosen:
            surplus = display(number(row["amounts"][year]["cells"][0]))
            tested.append((name, close(revenue - expense, surplus), revenue - expense - surplus))
    if tested or revenue == expense or None in chosen:
        return checks + tested
    below = max(chosen)
    for row in block["rows"]:
        cells = row["amounts"].get(year, {}).get("cells", [])
        if row["row"] > below and len(cells) == 1 and SURPLUS.fullmatch(row["norm"] or ""):
            surplus = display(number(cells[0]))
            if close(revenue - expense, surplus):
                return checks + [(name, True, revenue - expense - surplus)]
    return checks


def cross_checks(blocks, cls, year, value):
    if cls not in CROSS:
        return []
    role, name, pattern = CROSS[cls]
    found = []
    for block in blocks:
        if block.get("status") != "ok" or block["role"] != role:
            continue
        for row in block["rows"]:
            cells = row["amounts"].get(year, {}).get("cells", [])
            if row["norm"] and len(cells) == 1 and pattern.fullmatch(row["norm"]):
                found.append(display(number(cells[0])))
    hit = next((foundValue for foundValue in found if close(foundValue, value)), None)
    if hit is not None:
        return [(name, True, value - hit)]
    if len(set(found)) == 1:
        return [(name, False, value - found[0])]
    return []


def solve(block, year, opts, fixed, check=True):
    lines = sorted(set(opts) | set(fixed))
    choices = [[fixed[line]] if line in fixed else opts[line] + [None] for line in lines]
    required = {
        line for line in lines if line in fixed or any(option["tier"] not in OPTIONAL for option in opts[line])
    }
    space = 1
    for choice in choices:
        space *= len(choice)
    if space > 20000:
        return {}, "ambiguous", []
    combined = combined_values(block, year) if block["role"] == "position" else []
    scored, nearest = [], None
    for pick in product(*choices):
        chosen = {line: selection for line, selection in zip(lines, pick, strict=True) if selection is not None}
        if not required <= chosen.keys():
            continue
        cells = [
            (selection["sheet"], selection["cell"])
            for selection in chosen.values()
            if not (
                selection["tier"] == "promoted"
                and (chosen.get(selection["promoted_from"]) or {}).get("cell") == selection["cell"]
            )
        ]
        if len(set(cells)) != len(cells):
            continue
        values = {line: selection["value"] for line, selection in chosen.items()}
        if not check:
            checks = []
        elif block["role"] == "position":
            checks = position_checks(values, combined)
        else:
            checks = performance_checks(block, year, values, {line: selection["rownum"] for line, selection in chosen.items()})
        failed = [check for check in checks if not check[1]]
        if failed:
            if nearest is None or (-len(chosen), len(failed)) < nearest[0]:
                nearest = ((-len(chosen), len(failed)), failed)
            continue
        checkNames = {name for name, _, _ in checks}
        badPromo = False
        for line, selection in chosen.items():
            if selection["tier"] != "promoted":
                continue
            if selection.get("promoted_kind") == "single_subsection":
                parent = selection["promoted_from"]
                currentClass, noncurrentClass = PARENTS[parent]
                if f"{parent} = {currentClass} + {noncurrentClass}" not in checkNames:
                    badPromo = True
                    break
            elif "A = L + E" not in checkNames:
                badPromo = True
                break
        if badPromo:
            continue
        score = (len(chosen), len(checks), -sum(RANK[selection["tier"]] for selection in chosen.values()))
        scored.append((score, chosen, checks))
    if not scored:
        return {}, "identity_failed", nearest[1] if nearest else []
    best = max(score for score, _, _ in scored)
    top = [(combination, checks) for score, combination, checks in scored if score == best]
    if len({tuple(sorted((line, selection["cell"]) for line, selection in combination.items())) for combination, _ in top}) > 1:
        agreed = {}
        for line in lines:
            picks = {(combination.get(line) or {}).get("cell") for combination, _ in top}
            if len(picks) == 1 and None not in picks:
                agreed[line] = top[0][0][line]
        return agreed, "ambiguous", top[0][1]
    return top[0][0], "ok", top[0][1]


def promote(block, year, opts, fixed):
    for parent, (currentClass, noncurrentClass) in PARENTS.items():
        if not opts.get(parent) and parent not in fixed and len(opts.get(currentClass, [])) == 1:
            if not opts.get(noncurrentClass) and not nonzero_section(block, year, SECTION[parent], "noncurrent"):
                child = opts[currentClass][0]
                opts[parent] = [child | dict(cls=parent, tier="promoted", promoted_from=currentClass)]
        if (
            not opts.get(noncurrentClass)
            and noncurrentClass not in fixed
            and (opts.get(parent) or parent in fixed)
            and (opts.get(currentClass) or currentClass in fixed)
        ):
            taken = {option["row"] for option in opts.get(parent, []) + opts.get(currentClass, [])}
            for key in (parent, currentClass):
                if key in fixed:
                    taken.add(fixed[key]["row"])
            noncurrentOptions = []
            for row in block["rows"]:
                if row["id"] in taken or row["combined"]:
                    continue
                if row["section"] == SECTION[parent] and row["subsection"] == "noncurrent":
                    cells = row["amounts"].get(year, {}).get("cells", [])
                    if len(cells) == 1 and display(number(cells[0])) != 0:
                        noncurrentOptions.append(row)
            if len(noncurrentOptions) == 1:
                cand = candidate(block, noncurrentOptions[0], noncurrentClass, year, "promoted")
                if cand is not None:
                    opts[noncurrentClass] = [cand | dict(promoted_from=parent, promoted_kind="single_subsection")]


def prefer_totals(opts):
    for cls, cands in opts.items():
        if len(cands) < 2:
            continue
        values = {candidate["value"] for candidate in cands}
        if len(values) != 1:
            continue
        enclosing = [
            candidate for candidate in cands if {otherCandidate["rownum"] for otherCandidate in cands if otherCandidate is not candidate} <= set(candidate["children"])
        ]
        if len(enclosing) == 1:
            opts[cls] = enclosing


def fixed_for(block, year, baseline):
    out = {}
    for cls, fixedValue in baseline.items():
        if not fixedValue or fixedValue.get("sheet") != block["sheet"]:
            continue
        for row in block["rows"]:
            cells = row["amounts"].get(year, {}).get("cells", [])
            if len(cells) == 1 and cells[0]["address"] == fixedValue["cell"]:
                out[cls] = candidate(block, row, cls, year, "first_pass")
    return out


def proposals(blocks, cls, year):
    out = []
    for block in blocks:
        for row in block["rows"]:
            for attempt in (row.get("account") or {}).get("tried", []):
                if attempt["cls"] == cls:
                    modelAnswer = row.get("model") or row.get("head") or {}
                    out.append(
                        dict(
                            row=row["id"],
                            caption=row["caption"],
                            tier=attempt["tier"],
                            rejected=attempt["rejected"] or "not chosen by the joint solve",
                            p=modelAnswer.get("p") if attempt["tier"] in LEARNED else None,
                        )
                    )
    return out


def assign(blocks, year, baseline, classes, reread, identities=True):
    usable = [block for block in blocks if block.get("status") == "ok" and block["role"] in ("position", "performance")]
    perBlock = {}
    for block in usable:
        opts = options(block, year, set(classes) | {childClass for parentPair in PARENTS.values() for childClass in parentPair})
        prefer_totals(opts)
        fixed = fixed_for(block, year, baseline)
        if identities:
            promote(block, year, opts, fixed)
        mine = {accountClass: option for accountClass, option in opts.items() if accountClass in classes}
        chosen, status, checks = solve(block, year, mine, fixed, identities)
        perBlock[block["id"]] = (block, chosen, status, checks)
    out = {}
    for cls in classes:
        found = [(block, choices[cls], status, checks) for block, choices, status, checks in perBlock.values() if cls in choices]
        failed = {block["id"]: status for block, choices, status, _ in perBlock.values() if status != "ok" and cls not in choices}
        if len(found) == 1:
            block, pick, status, checks = found[0]
            if identities:
                checks = list(checks) + cross_checks(blocks, cls, year, pick["value"])
            named = [dict(name=checkName, holds=holds, residual=str(residual)) for checkName, holds, residual in checks]
            source = reread(pick["sheet"], pick["cell"])
            ok = source is not None and display(source) == pick["value"]
            out[cls] = pick | dict(
                status="read"
                if pick["tier"] == "first_pass"
                else "promoted"
                if pick["tier"] == "promoted"
                else "semantic",
                evidence=tier(cls, named, block.get("scope", "")),
                checked=ok,
                source=str(source),
                checks=named,
                reason="" if ok else "reread_mismatch",
                value=str(pick["value"]),
                children=[int(child) for child in pick["children"]],
            )
            if not ok:
                out[cls]["cell"] = ""
        elif len(found) > 1:
            values = {str(pick["value"]) for _, pick, _, _ in found}
            out[cls] = dict(
                reason="ambiguous" if len(values) == 1 else "sheets_disagree",
                cell="",
                proposals=proposals(blocks, cls, year),
            )
        else:
            out[cls] = dict(
                reason=explain(blocks, cls, year, failed),
                cell="",
                proposals=proposals(blocks, cls, year),
            )
            if out[cls]["reason"] == "identity_failed":
                out[cls]["failed_equations"] = [
                    dict(name=checkName, residual=str(residual))
                    for block, _, status, checks in perBlock.values()
                    if status == "identity_failed" and block["role"] == ROLE[cls]
                    for checkName, _, residual in checks
                ]
    return out


def explain(blocks, cls, year, failed):
    mine = [block for block in blocks if block["role"] == ROLE[cls]]
    if not mine:
        return "no_statement"
    okBlocks = [block for block in mine if block.get("status") == "ok"]
    if not okBlocks:
        statuses = Counter(block.get("status") for block in mine)
        return statuses.most_common(1)[0][0] or "no_statement"
    if any(block["id"] in failed for block in okBlocks):
        if all(failed.get(block["id"]) == "identity_failed" for block in okBlocks):
            return "identity_failed"
        return "ambiguous"
    rows = [row for block in okBlocks for row in block["rows"]]
    rejected = [
        attempt["rejected"] for row in rows for attempt in row.get("account", {}).get("tried", []) if attempt["cls"] == cls
    ]
    hits = [row for row in rows if (row.get("account") or {}).get("cls") == cls]
    if hits:
        if any(hit["amounts"].get(year, {}).get("uncached") for hit in hits):
            return "uncached_formula"
        if any(len(hit["amounts"].get(year, {}).get("cells", [])) > 1 for hit in hits):
            return "ambiguous"
        return "no_amount"
    if rejected:
        return Counter(rejected).most_common(1)[0][0]
    return "no_candidate"
