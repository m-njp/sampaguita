"""Training labels for Sampaguita 2.5P from independent labelling functions (data programming)."""

import re
from collections import defaultdict
from decimal import Decimal

from sampaguita.accounting.accountSolver import (
    COMPONENTS,
    CROSS,
    HIGHLIGHT_PATTERNS,
    assign,
    classify,
    close,
    conflict,
    proven,
)
from sampaguita.core.shared import display, number
from sampaguita.model.faceStatementOntology import CLASS, EXPANDED, LOOKUP, NONE, ROLE, SECTION

DETERMINISTIC = ("T", "M", "S")


def text_vote(row):
    cls = LOOKUP.get(row["norm"])
    if not cls and row["norm"]:
        cls = next((CLASS[line] for line, pattern in HIGHLIGHT_PATTERNS.items() if re.fullmatch(pattern, row["norm"])), None)
    if not cls:
        return None
    return cls if cls in EXPANDED else NONE


def allowed(block, row):
    return [accountClass for accountClass in EXPANDED if ROLE[accountClass] == block["role"] and not conflict(block, row, accountClass)]


def structure_vote(block, row, proposed):
    fits = [proposal for proposal in proposed if proposal != NONE and not conflict(block, row, proposal)]
    rejected = [proposal for proposal in proposed if proposal != NONE and conflict(block, row, proposal)]
    if fits:
        want = {SECTION.get(fit) for fit in fits}
        if len(set(fits)) == 1 and (None in want or row["section"] in want):
            return fits[0]
        return None
    return NONE if rejected else None


def value(row, year):
    cells = row["amounts"].get(year, {}).get("cells", [])
    return display(number(cells[0])) if len(cells) == 1 else None


def cells(blocks):
    out = {}
    for block in blocks:
        for row in block["rows"]:
            for amount in row["amounts"].values():
                for cell in amount["cells"]:
                    out[block["sheet"], cell["address"]] = number(cell)
    return out


def usable(blocks):
    return [block for block in blocks if block.get("status") == "ok" and block["role"] in ("position", "performance")]


def math_votes(blocks, years):
    votes = defaultdict(set)
    for block in usable(blocks):
        for row in block["rows"]:
            row["account"] = classify(block, row, tiers=("alias", "pattern"))
    lookup = cells(blocks)
    for year in years:
        picks = assign(blocks, year, {}, EXPANDED, lambda sheetId, caption: lookup.get((sheetId, caption)), True)
        exact, chosen = {}, {}
        for cls, pick in picks.items():
            if pick.get("cell") and pick.get("checked"):
                chosen[cls] = pick
                if proven(cls, pick.get("checks", [])):
                    exact[cls] = pick
                    votes[pick["row"]].add(cls)
        for block in usable(blocks):
            mine = {accountClass: pick for accountClass, pick in exact.items() if pick["block"] == block["id"]}
            for row in block["rows"]:
                textVote = text_vote(row)
                if textVote and textVote != NONE and textVote in mine and mine[textVote]["row"] != row["id"]:
                    votes[row["id"]].add(NONE)
            _complete(block, year, mine, {accountClass: pick for accountClass, pick in chosen.items() if pick["block"] == block["id"]}, votes)
            _cross(blocks, block, year, chosen, votes)
    return votes


def closing(blocks, cls, year):
    role, _, pattern = CROSS[cls]
    found = {
        rowValue
        for block in usable_any(blocks, role)
        for row in block["rows"]
        if row["norm"] and pattern.fullmatch(row["norm"]) and (rowValue := value(row, year)) is not None
    }
    return next(iter(found)) if len(found) == 1 else None


def usable_any(blocks, role):
    return [block for block in blocks if block.get("status") == "ok" and block["role"] == role]


def _cross(blocks, block, year, chosen, votes):
    if block["role"] != "position":
        return
    for cls in CROSS:
        want = closing(blocks, cls, year)
        if not want:
            continue
        if cls in chosen and chosen[cls]["block"] == block["id"]:
            continue
        taken = {pick["row"] for pick in chosen.values() if pick["block"] == block["id"]}
        hits = _hits(block, year, cls, want, taken)
        if len(hits) == 1:
            votes[hits[0]["id"]].add(cls)


def _hits(block, year, cls, want, taken):
    return [
        row
        for row in block["rows"]
        if row["id"] not in taken
        and row["section"] == SECTION[cls]
        and not conflict(block, row, cls)
        and (rowValue := value(row, year)) is not None
        and close(rowValue, want)
    ]


def _complete(block, year, exact, chosen, votes):
    get = {accountClass: Decimal(pick["value"]) for accountClass, pick in exact.items()}
    taken = {pick["row"] for pick in chosen.values()}
    if block["role"] == "position" and "assets" in get:
        targets = {}
        if "equity" in get:
            targets["liabilities"] = get["assets"] - get["equity"]
        if "liabilities" in get:
            targets["equity"] = get["assets"] - get["liabilities"]
        for cls, want in targets.items():
            if cls not in exact and len(hits := _hits(block, year, cls, want, taken)) == 1:
                votes[hits[0]["id"]].add(cls)
    if block["role"] == "performance" and "expense" in get:
        missing = [component for component in COMPONENTS if component not in chosen]
        if len(missing) != 1:
            return
        want = get["expense"] - sum(Decimal(chosen[component]["value"]) for component in COMPONENTS if component in chosen)
        if want and len(hits := _hits(block, year, missing[0], want, taken)) == 1:
            votes[hits[0]["id"]].add(missing[0])
            for component in COMPONENTS:
                if component in chosen:
                    votes[chosen[component]["row"]].add(component)


def decide(votes):
    deterministicVotes = {source: vote for source, vote in votes.items() if source in DETERMINISTIC and vote}
    if len(set(deterministicVotes.values())) > 1:
        return None
    pool = [vote for vote in votes.values() if vote]
    for label in set(pool):
        support = [source for source, vote in votes.items() if vote == label]
        dissent = [source for source, vote in votes.items() if vote and vote != label]
        if len(support) >= 2 and not dissent:
            return label
    return None


def label_book(blocks, years):
    maths = math_votes(blocks, years)
    out = {}
    for block in usable(blocks):
        for row in block["rows"]:
            if not any(amount["cells"] for amount in row["amounts"].values()):
                continue
            textVote = text_vote(row)
            mathVotes = maths.get(row["id"], set())
            mathVotes = next(iter(mathVotes)) if len(mathVotes) == 1 else (None if not mathVotes else "conflict")
            if mathVotes == "conflict":
                continue
            structureVote = structure_vote(block, row, {vote for vote in (textVote, mathVotes) if vote})
            votes = dict(T=textVote, M=mathVotes, S=structureVote)
            out[row["id"]] = dict(votes=votes, label=decide(votes))
    for block in usable(blocks):
        held = defaultdict(set)
        for row in block["rows"]:
            label = (out.get(row["id"]) or {}).get("label")
            if label and label != NONE:
                held[label].add(row["id"])
        for row in block["rows"]:
            record = out.get(row["id"])
            if record is None or record["label"]:
                continue
            classes = allowed(block, row)
            if all(held[accountClass] - {row["id"]} for accountClass in classes):
                record["votes"]["U"] = NONE
                dissent = [source for source in DETERMINISTIC if record["votes"][source] and record["votes"][source] != NONE]
                if not dissent:
                    record["label"] = NONE
    return out
