"""Plain sentences for the clues on the page Where to Look. Every number in them is read from the clue."""

import re

from sampaguita.clues.propertyFlow import added_up
from sampaguita.reports.builders.findingWording import FUNDS

PAGES = {
    "position": "Financial Position",
    "performance": "Financial Performance",
    "cash": "Cash Flows",
    "changes": "Changes in Equity",
    "budget": "Budget Comparison",
}
MEASURES = {"final": "final budget", "original": "original budget", "actual": "actual"}
NAMES = {
    "pages disagree": "Pages Disagree",
    "another town's page": "Same Page as Another Town",
    "last year changed": "Last Year Changed",
    "over the budget": "Over the Budget",
    "far from expected": "Far From Expected",
    "money moved": "Money Moved",
    "repeated page": "Same as Last Year",
    "property not explained": "Grew More Than Was Bought",
}
REASONS = {
    "pages disagree": ["One page counts what was earned and the other what was received.", "A late entry reached only one of the pages."],
    "another town's page": ["The wrong page was put into the file. The town's own figures may be correct elsewhere."],
    "last year changed": ["The town corrected last year and did not mark it as restated.", "The same money was moved to another line."],
    "over the budget": ["A supplemental budget was approved and is missing from this page."],
    "far from expected": ["A large project, grant or loan started or ended.", "The town moved to a new account or a new way of counting."],
    "money moved": ["An account was renamed or moved, and the total stayed the same."],
    "repeated page": ["The page was not updated yet."],
    "property not explained": [
        "Older roads or buildings were entered in the books for the first time.",
        "Property was donated, or work was finished this year and paid in another year.",
    ],
}
NUMBERING = re.compile(r"^\s*(?:(?:\(?[a-zA-Z0-9]{1,2}[.)])\s*)+")
LONGEST_CAPTION = 70


def line_name(caption):
    """The printed label without its numbering, as a name inside a sentence."""
    text = re.sub(r"\s+", " ", NUMBERING.sub("", caption)).strip(" :.-")
    text = re.sub(r"^(?:less|add)\s*:?\s+", "", text, flags=re.I)
    text = re.sub(r"\b(non)\s*-\s*", r"\1-", text, flags=re.I)
    if text.isupper():
        text = text.title()
    return text if len(text) <= LONGEST_CAPTION else text[:LONGEST_CAPTION].rsplit(" ", 1)[0] + "…"


def exact(amount):
    return f"{'−' if amount < 0 else ''}₱{abs(amount):,.2f}"


def pesos(amount):
    """₱385.5 million: short enough to read once. The exact amount stands in the table below the sentence."""
    sign, size = "−" if amount < 0 else "", abs(amount)
    for unit, name in ((1e9, "billion"), (1e6, "million")):
        if size >= unit:
            return f"{sign}₱{size / unit:,.{2 if unit == 1e9 else 1}f} {name}"
    return f"{sign}₱{size:,.0f}"


def told_apart(*amounts):
    """The amounts in short form, or exact when the short forms would look the same."""
    short = [pesos(amount) for amount in amounts]
    return short if len(set(short)) == len(set(amounts)) else [exact(amount) for amount in amounts]


def page_name(printed):
    return PAGES.get(printed["statement"], "a schedule")


def fund_words(printed):
    fund = FUNDS.get(printed["fund"].upper())
    return f", {fund}" if fund else ""


def pages_disagree(clue):
    groups = {}
    for printed in clue["printed"]:
        groups.setdefault(round(abs(printed["amount"]), 0), []).append(printed)
    amounts = told_apart(*(abs(group[0]["amount"]) for group in groups.values()))
    parts = []
    for amount, group in zip(amounts, groups.values(), strict=True):
        pages = sorted({page_name(printed) + (f" for {printed['year']}" if printed["year"] != clue["year"] else "") for printed in group})
        parts.append(f"{amount} on {' and '.join(pages)}")
    return f"{line_name(clue['printed'][-1]['caption'])}: {', but '.join(parts)}."


def last_year_changed(clue):
    old, new = clue["printed"][:2]
    before, after = told_apart(old["amount"], new["amount"])
    return f"{line_name(new['caption'])} for {new['year']}: {before} in the {old['report_year']} report, but {after} in the {new['report_year']} report."


def far_from_expected(clue):
    now = clue["printed"][-1]["amount"]
    amount, low, high = told_apart(now, clue["low"], clue["high"])
    return f"{line_name(clue['printed'][-1]['caption'])}: {amount}. Judging by last year and the other towns, {low} to {high} would be usual."


def money_moved(clue):
    low, high = clue["printed"][:2]
    return (
        f"{line_name(low['caption'])} came out about {pesos(clue['gap'])} lower than expected, "
        f"and {line_name(high['caption'])} higher by almost the same amount."
    )


def over_budget(clue):
    final, actual = clue["printed"][:2]
    limit, spent = told_apart(final["amount"], actual["amount"])
    return f"{spent} was spent on {line_name(actual['caption'])}. The final budget was {limit}."


def copied_page(clue):
    return f"{clue['count']} large amounts on this page are exactly the same as on the page of {clue['other_town']}."


def repeated_page(clue):
    return f"{clue['count']} amounts on this page are exactly the same as last year's."


def property_not_explained(clue):
    opening, *bought, _, closing = clue["printed"]
    return (
        f"{line_name(closing['caption'])} went from {pesos(opening['amount'])} to {pesos(closing['amount'])}, but only "
        f"{pesos(added_up(bought))} was bought. About {pesos(clue['gap'])} of the increase is not explained."
    )


SENTENCES = {
    "property not explained": property_not_explained,
    "pages disagree": pages_disagree,
    "another town's page": copied_page,
    "last year changed": last_year_changed,
    "over the budget": over_budget,
    "far from expected": far_from_expected,
    "money moved": money_moved,
    "repeated page": repeated_page,
}


def sentence(clue):
    return SENTENCES[clue["kind"]](clue)


def reasons(clues):
    out = []
    for clue in clues:
        out += [reason for reason in REASONS[clue["kind"]] if reason not in out]
    return out
