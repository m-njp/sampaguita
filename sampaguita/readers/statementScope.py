"""What a statement covers and what its columns mean, read only from its printed title, tab name and headings."""

import re

WHOLE_TOWN = re.compile(r"consolidated|all funds")
FUND_NAMES = re.compile(r"\b(?:general|special education|trust) fund\b")
FUND_LETTERS = re.compile(r"\b(?:gf|sef|tf)\b")
EVERY_FUND = tuple(re.compile(rf"\b(?:{words})\b") for words in ("gf|gen|general", "sef|special education", "tf|trust"))
FUND = r"(?:gf|sef|tf|(?:general|special education|trust) fund)"
FUND_TITLE = re.compile(rf"\bfinancial (?:position|performance|condition) {FUND}\b(?! (?:and )?{FUND}\b)")
NOT_ACTUAL = re.compile(
    r"\b(?:budget(?:ed|s)?|appropriations?|allotments?|obligations?|estimate[sd]?|forecast|projected|target|variance)\b"
)
THIS_YEAR = re.compile(r"(?:this|current) (?:year|period)(?: amount)?(?: as)?(?: restated)?")
LAST_YEAR = re.compile(r"(?:last|prior|previous|preceding) (?:year|period)(?: amount)?(?: as)?(?: restated)?")
STATED = "whole town"
NOT_STATED = "scope not stated"


def one_fund(title, tabName=""):
    """True when the title or tab names a fund and nothing says the sheet covers all of them.

    A sheet that heads its columns General, SEF and Trust covers every fund, so all three names count as all funds,
    unless the statement title itself ends in one fund.
    """
    if WHOLE_TOWN.search(title) or WHOLE_TOWN.search(tabName):
        return False
    if FUND_NAMES.search(title) or FUND_TITLE.search(title):
        return True
    printed = f"{title} {tabName}"
    return bool(FUND_LETTERS.search(printed)) and not all(name.search(printed) for name in EVERY_FUND)


def coverage(title, tabName=""):
    printed = f"{title} {tabName}"
    stated = WHOLE_TOWN.search(printed) or all(name.search(printed) for name in EVERY_FUND)
    return STATED if stated else NOT_STATED


def not_actual(headings):
    """True when a heading over the column says it holds a budget, an estimate or a variance, not the actual amount."""
    return any(NOT_ACTUAL.search(heading) for heading in headings)
