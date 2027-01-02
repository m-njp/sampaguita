from functools import lru_cache
from os.path import commonprefix

from sampaguita.core.policy import load_policy
from sampaguita.model.classNames import EXPANDED, LABELS, NONE, PERFORMANCE, POSITION
from sampaguita.readers.statementColumns import norm

__all__ = ["EXPANDED", "LABELS", "NONE", "PERFORMANCE", "POSITION"]

ACCOUNTS = {label: account for label, account in load_policy().accounts.items() if label != NONE}
ROLE = {label: account["statement"] for label, account in ACCOUNTS.items()}
HIGHLIGHTS = load_policy().highlights
CLASS = load_policy().highlightClassMap
SECTION = {label: account["requiredSection"] for label, account in ACCOUNTS.items() if account["requiredSection"]}
FORBIDDEN = {label: frozenset(account["forbiddenSections"]) for label, account in ACCOUNTS.items() if account["forbiddenSections"]}
SUBSECTION = {label: account["requiredSubsection"] for label, account in ACCOUNTS.items() if account["requiredSubsection"]}
LONG_WORD = 8
OTHER_NAMES = {
    "equity": ("Total net assets/equity", "Total government equity", "Total equity"),
    "revenue": ("Total revenues", "Total income"),
    "expense": ("Total operating expenses", "Total current operating expenses"),
    "receivable": ("Accounts receivable", "Receivables", "Receivables - net"),
    "cash": ("Total cash",),
    "ppe": ("Property, plant and equipment - net",),
    "surplus": ("Surplus (deficit) for the period",),
    "tax": ("Tax revenues",),
    "personnel": ("Personal services",),
    "mooe": ("Total MOOE", "Total maint. and other operating expenses"),
}
OUTSIDE = {
    "due_from_funds": ("Due from other funds", "Due from other fund"),
    "due_to_funds": ("Due to other funds", "Due to other fund", "Due to other funds (SEF)"),
    "subsidy_in": ("Subsidy from other funds", "Subsidies from other funds"),
    "subsidy_out": ("Subsidy to other funds", "Subsidies to other funds"),
    "drrmf_sender": (
        "Transfers of unspent current year DRRM funds to the trust funds",
        "Transfer of unspent current year DRRM funds to the trust fund",
        "Transfers of unspent current year DRRM funds to the trust fund",
    ),
    "drrmf_closing": (
        "Trust liabilities - disaster risk reduction and management fund",
        "Trust liabilities - LDRRMF",
        "Trust liabilities - DRRMF",
    ),
    "payable": ("Accounts payable",),
    "cash_inflow": ("Total cash inflows", "Total cash inflow"),
    "cash_outflow": ("Total cash outflows", "Total cash outflow"),
    "nontax": ("Total non-tax revenue", "Total non-tax revenues"),
    "beginning_equity": (
        "Government equity - beg.",
        "Government equity, beginning",
        "Net assets/equity - beg.",
        "Net assets/equity, beginning",
        "Beginning balance",
    ),
}


def spellings(name):
    names = [name] if name.startswith("Total ") else [name, f"Total {name}"]
    for shorter in (("-", ""), (" and ", " & ")):
        names += [written.replace(*shorter) for written in names if shorter[0].strip() in written]
    return {norm(written) for written in names}


def _lookup():
    table = {}
    if set(OUTSIDE) & set(LABELS) or tuple(OUTSIDE) != load_policy().outsideAccounts:
        raise ValueError("The outside lines differ from the audit policy")
    names = {label: (account["name"], *OTHER_NAMES.get(label, ())) for label, account in ACCOUNTS.items()}
    for cls, written in [*names.items(), *OUTSIDE.items()]:
        for key in {spelling for name in written for spelling in spellings(name)}:
            if table.setdefault(key, cls) != cls:
                raise ValueError(f"Two accounts share a name: {key}")
    return table


LOOKUP = _lookup()


def one_letter_apart(one, other):
    start = len(commonprefix([one, other]))
    one, other = one[start:], other[start:]
    end = len(commonprefix([one[::-1], other[::-1]]))
    left, right = one[: len(one) - end], other[: len(other) - end]
    return max(len(left), len(right)) == 1 or (len(left) == 2 and left == right[::-1])


def is_typing_slip(text, known):
    words, knownWords = text.split(), known.split()
    if len(words) != len(knownWords):
        return False
    different = [(word, knownWord) for word, knownWord in zip(words, knownWords, strict=True) if word != knownWord]
    return len(different) == 1 and len(different[0][1]) >= LONG_WORD and one_letter_apart(*different[0])


@lru_cache(maxsize=None)
def account_of(text):
    if not text or text in LOOKUP:
        return LOOKUP.get(text)
    found = {account for known, account in LOOKUP.items() if is_typing_slip(text, known)}
    return found.pop() if len(found) == 1 else None
