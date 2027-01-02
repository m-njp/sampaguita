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
OUTSIDE = load_policy().outsideAccounts


def spellings(name):
    names = [name] if name.startswith("Total ") else [name, f"Total {name}"]
    for shorter in (("-", ""), (" and ", " & ")):
        names += [written.replace(*shorter) for written in names if shorter[0].strip() in written]
    return {norm(written) for written in names}


def _lookup():
    table = {}
    names = {label: (account["name"], *load_policy().otherNames.get(label, ())) for label, account in ACCOUNTS.items()}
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
