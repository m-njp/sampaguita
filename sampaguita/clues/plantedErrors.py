"""How well the clues notice errors that were planted on purpose.

One error goes into one report at a time. Every usual change and every habit is measured without the town that is
judged. The names of the lines were joined with all towns present, so this is a development result.
"""

import copy
import math
import random
from collections import Counter

import numpy as np

from sampaguita.clues import expectedAmounts, leads
from sampaguita.clues.matchingFigures import settled

SEED = 20270101
MOVED = 0.3
MAIN = 0.45
FEWEST_JUDGED = 6
PERSONNEL = "personnel services"
OTHER_EXPENSES = "maintenance and other operating expenses"
PROPERTY = "property plant and equipment"


def swapped(amount):
    """The amount with its first pair of different neighbouring digits exchanged."""
    digits = list(str(int(abs(amount))))
    for position in range(len(digits) - 1):
        if digits[position] != digits[position + 1]:
            digits[position], digits[position + 1] = digits[position + 1], digits[position]
            return float("".join(digits)) * (1 if amount >= 0 else -1)
    return amount


def current(slots, statement, name, fund="all", age=0):
    return slots.get((statement, name, fund, "amount", age))


def replace(slots, place, amount):
    slots[place] = [dict(figure, amount=amount) for figure in slots[place]]


def one_page(slots, change):
    """One statement prints another amount than the others."""
    place = ("performance", "share from internal revenue collections", "all", "amount", 0)
    amount = settled(slots[place]) if place in slots else None
    partners = [("cash", "share from internal revenue allotment", "all", "amount", 0), ("budget", "share from the national internal revenue taxes ira", "all", "actual", 0)]
    if not amount or not any(partner in slots for partner in partners):
        return None
    replace(slots, place, change(amount))
    return {place[1]}


def last_year(slots, change):
    place = ("position", "total assets", "all", "amount", 1)
    if place not in slots or not settled(slots[place]):
        return None
    replace(slots, place, change(settled(slots[place])))
    return {place[1]}


def personnel_moved(slots, _):
    """Personnel booked as other operating expenses, on every page of the statement; the total stays right."""
    lines = [current(slots, "performance", name) for name in (PERSONNEL, OTHER_EXPENSES)]
    if any(not line or not settled(line) for line in lines):
        return None
    part = MOVED * settled(lines[0])
    for name, change in ((PERSONNEL, -part), (OTHER_EXPENSES, part)):
        place = ("performance", name, "all", "amount", 0)
        replace(slots, place, settled(slots[place]) + change)
    return {PERSONNEL, OTHER_EXPENSES}


def property_inflated(slots, _):
    """Property and equity raised together, so the balance sheet still balances."""
    line = current(slots, "position", PROPERTY)
    if not line or not settled(line):
        return None
    part = MOVED * settled(line)
    for name in (PROPERTY, "total non current assets", "total assets", "government equity", "total liabilities and net assets equity"):
        place = ("position", name, "all", "amount", 0)
        if place in slots and settled(slots[place]):
            replace(slots, place, settled(slots[place]) + part)
    place = ("changes", "balance at december 31", "all", "amount", 0)
    if place in slots and settled(slots[place]):
        replace(slots, place, settled(slots[place]) + part)
    return {PROPERTY, "total non current assets", "total assets", "government equity"}


ERRORS = {
    "one page 30% higher": (one_page, lambda amount: amount * 1.3),
    "one page, two digits swapped": (one_page, swapped),
    "last year 10% higher": (last_year, lambda amount: amount * 1.1),
    "30% of personnel booked as other expenses": (personnel_moved, None),
    "property and equity 30% higher": (property_inflated, None),
}


def main_lines(contents):
    """Lines of the balance sheet and the performance statement that most towns print, by the share in MAIN."""
    seen = Counter(
        place[:2]
        for slots in contents.reports.values()
        for place in slots
        if place[0] in ("position", "performance") and place[2:] == ("all", "amount", 0)
    )
    return {line for line, count in seen.items() if count >= MAIN * len(contents.reports)}


def surprise(contents, expected, report, lines):
    """The two rarest changes among the main lines, the score compared with the older town-history score."""
    found = [
        -math.log(verdict["rarity"])
        for place, _, _, _, _, verdict in expectedAmounts.judged(contents, expected, report)
        if place[2] == "all" and place[:2] in lines
    ]
    return sum(sorted(found, reverse=True)[:2]) if len(found) >= FEWEST_JUDGED else None


def area(clean, planted):
    clean = np.asarray(clean)
    return float(np.mean([(np.sum(clean < score) + 0.5 * np.sum(clean == score)) / len(clean) for score in planted]))


def test_errors(contents):
    chooser = random.Random(SEED)
    expected = expectedAmounts.Expected(contents.reports)
    lines = main_lines(contents)
    out = {}
    before = {record["town"] + str(record["year"]): record for record in leads.judge(contents)}
    for name, (plant, change) in ERRORS.items():
        reports = sorted(contents.reports)
        chooser.shuffle(reports)
        clean, planted, noticed, named, tried = [], [], 0, 0, 0
        for report in reports:
            slots = contents.reports[report]
            changed = {place: copy.copy(printed) for place, printed in slots.items()}
            names = plant(changed, change)
            if not names:
                continue
            tried += 1
            untouched = surprise(contents, expected, report, lines)
            old = before[report[1] + str(report[2])]
            contents.reports[report] = changed
            try:
                if untouched is not None:
                    clean.append(untouched)
                    planted.append(surprise(contents, expected, report, lines))
                record = leads.judge(contents, [report], expected)[0]
            finally:
                contents.reports[report] = slots
            wanted = {contents.family(statement, line) for statement in ("position", "performance") for line in names}
            top = {(place["statement"], place["name"]) for place in record["places"][:3]}
            known = {(place["statement"], place["name"]): place["size"] for place in old["places"]}
            fresh = [place for place in record["places"] if place["size"] > known.get((place["statement"], place["name"]), 0) * 1.01]
            noticed += any((place["statement"], place["name"]) in wanted for place in fresh)
            named += bool(top & wanted)
        out[name] = dict(reports=tried, noticed=noticed, among_first_three=named, area=round(area(clean, planted), 3))
    return out
