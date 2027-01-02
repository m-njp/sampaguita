import re
from collections import Counter

from sampaguita.clues.newWorkbook import key_of

CAPITAL = r"(?:St[ao]\. ?)?[A-ZÑ][\w'’-]*"
NAME = rf"{CAPITAL}(?: (?:(?:de|del|dela|la|las|los) )*{CAPITAL})*"
GOVERNED = re.compile(rf"\b(?i:municipality|municipal government|lgu|city government|city) (?i:of) (?P<name>{NAME})")
YEAR = re.compile(r"\b(?:CY|(?i:calendar years?|fiscal year|december 31,?)) ?(?P<name>20\d\d)\b")
FEWEST_MENTIONS = 3
CLEAR_LEAD = 1.5
YEAR_SHARE = 0.5


def known_part(name, known):
    words = name.split()
    shorter = [" ".join(words[:length]) for length in range(len(words), 0, -1)]
    return next((part for part in shorter if key_of(part) in known), name)


def most_mentioned(text, names):
    mentions = Counter()
    for key, written in names.items():
        mentions[key] = sum(len(re.findall(rf"\b{re.escape(name)}\b", text, re.IGNORECASE)) for name in written)
    first, second = [*mentions.most_common(2), ("", 0), ("", 0)][:2]
    return first[0] if first[1] >= FEWEST_MENTIONS and first[1] >= CLEAR_LEAD * second[1] else ""


def printed_town(text, towns):
    known = {key_of(town): town for town in towns}
    names = {key: {town} for key, town in known.items()}
    for match in GOVERNED.finditer(text):
        name = known_part(match["name"], known)
        names.setdefault(key_of(name), set()).add(name)
    key = most_mentioned(text, names)
    return known.get(key) or min(names.get(key, [""]))


def printed_year(text):
    years = Counter(int(match["name"]) for match in YEAR.finditer(text))
    return max((year for year, count in years.items() if count >= YEAR_SHARE * max(years.values())), default=None)


def printed_home(pages, towns):
    text = " ".join(" ".join(pages.values()).split())
    return printed_town(text, towns), printed_year(text)
