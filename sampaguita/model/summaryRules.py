import json
import math
import re
from collections import Counter
from functools import lru_cache

import numpy as np

from sampaguita.model.matchingScores import decide
from sampaguita.model.summaryMentions import ROOT, load

POSITION, PERFORMANCE, OBLIGATIONS = "financial position", "financial performance", "appropriations and obligations"
REVENUE = (("total revenue", "total income"), PERFORMANCE)
EXPENSES = (("current operating expenses", "total expenses"), PERFORMANCE)
ASSETS = (("total assets",), POSITION)
LIABILITIES = (("total liabilities",), POSITION)
EQUITY = (("government equity",), POSITION)
PROPERTY = (("property plant and equipment",), POSITION)
HEADLINES = (
    (r"(?:total )?(?:income|revenues?)(?: amounted to)?", REVENUE),
    (r"(?:total )?expenses?|(?:total )?expenditures?", EXPENSES),
    (r"net income.*|surplus.*", (("surplus deficit for the period",), PERFORMANCE)),
    (r"(?:total )?assets", ASSETS),
    (r"(?:total )?liabilities", LIABILITIES),
    (r"(?:total )?(?:gov(?:ernmen)?t )?equity|net assets(?: equity)?", EQUITY),
    (r"inventory", (("inventories",), POSITION)),
)
TOPICS = (
    (r".*\bequipment.*|.*\bppe\b.*", PROPERTY),
    (r".*\bappropriations?\b.*", (("grand total", "total appropriations"), OBLIGATIONS)),
    (r".*\ballotments?\b.*", (("grand total", "total appropriations"), OBLIGATIONS)),
    (r".*\bobligations?\b.*", (("grand total", "total appropriations"), OBLIGATIONS)),
)
LISTED = ((r"assets", ASSETS), (r"liabilities", LIABILITIES), (r"equity", EQUITY), (r"income|revenues?", REVENUE), (r"expenses?|expenditures?", EXPENSES))
LISTED_WORD = re.compile("|".join(f"(?P<kind{place}>\\b(?:{pattern})\\b)" for place, (pattern, _) in enumerate(LISTED)))
VERB = re.compile(r"\b(?:were|was|amount(?:ed|ing) ?to|totall?ed)\b")
LIST_REACH = 200
SHORT = {
    "ngas": "national government agencies",
    "nga": "national government agencies",
    "lgus": "local government units",
    "lgu": "local government units",
    "goccs": "government owned controlled corporations",
    "ngos": "non government organizations",
    "pos": "",
    "govt": "government",
    "drrm": "disaster risk reduction management",
    "ppe": "property plant equipment",
}
COLUMNS = {
    "appropriations": "appropriation",
    "appropriation": "appropriation",
    "allotments": "allotment",
    "allotment": "allotment",
    "obligations": "obligation",
    "obligation": "obligation",
}
BUDGET_COLUMNS = {"appropriation": "final", "allotment": "final", "obligation": "actual"}
FUND_POINTS = {"all funds": 0.25, "general fund": 0.1, "fund not stated": 0.1}
LAST_YEAR_REACH = 60
SMALL_WORDS = frozenset("a an and as at by for in is of on or p the was were with total".split())
EMPTY_WORDS = SMALL_WORDS | frozenset(
    "account accounts amount amounted amounting appearing balance balances book carrying cost net reported statements financial stated sum to totaling totalling totaled value valued year end which only equivalent".split()
)
LAST_YEAR = re.compile(r"\b(?:last|previous|prior) year")
TABLE_AMOUNTS = 3
UNSAFE = 0.5
SHARPNESS = 20.0
NOTHING = 0.7


def plain_words(text):
    return re.findall(r"[a-zñ]+", text.lower().replace("gov’t", "govt").replace("gov't", "govt"))


@lru_cache(maxsize=None)
def words(text):
    return tuple(word for short in plain_words(text) for word in SHORT.get(short, short).split())


def text_before(mention):
    before = mention["text"].split("Before: ", 1)[1].split("[amount]")[0].lower()
    return re.sub(r"amount \d+ of \d+:", " ", before)


def listed_meaning(before):
    verbs = list(VERB.finditer(before))
    if not verbs:
        return None
    verb = verbs[-1]
    sentence = before[max(0, verb.start() - LIST_REACH) : verb.start()].rsplit("#", 1)[-1]
    names = list(dict.fromkeys(match.lastgroup for match in LISTED_WORD.finditer(sentence)))
    place = before.count("#", verb.end())
    if len(names) < 2 or place >= len(names):
        return None
    return LISTED[int(names[place].removeprefix("kind"))][1]


def meaning(mention):
    plain = " ".join(plain_words(mention["row"]))
    for pattern, meant in HEADLINES:
        if re.fullmatch(pattern, plain):
            return meant
    before = text_before(mention)
    if mention["count"] < 3 and (found := listed_meaning(before)):
        return found
    for pattern, meant in TOPICS:
        if re.fullmatch(pattern, plain):
            return meant
    if not set(words(plain)) - EMPTY_WORDS:
        return PROPERTY if re.search(r"\bequipment\b|\bppe\b", before) else None
    return (plain,), ""


def year_of(mention):
    years = mention["years"].split()
    if years:
        return years[mention["place"]] if mention["place"] < len(years) else None
    if mention["count"] >= TABLE_AMOUNTS or mention["count"] == 2 and not VERB.search(text_before(mention)):
        return str(mention["reportYear"] - mention["place"]) if mention["place"] < 2 else None
    return str(mention["reportYear"] - bool(LAST_YEAR.search(text_before(mention)[-LAST_YEAR_REACH:])))


def rarity(reports):
    counts, total = Counter(), 0
    for report in reports.values():
        for text in report["cells"]:
            counts.update(set(words(text.split(" | ")[1])))
            total += 1
    return {word: math.log(1 + total / count) for word, count in counts.items()}


def likeness(wanted, offered, weights):
    shared = sum(weights.get(word, 8.0) for word in wanted & offered)
    both = math.sqrt(sum(weights.get(word, 8.0) for word in wanted) * sum(weights.get(word, 8.0) for word in offered))
    return shared / both if both else 0.0


def scores_of(mention, report, weights):
    scores = np.full(len(report["cells"]), -1.0)
    year, meant = year_of(mention), meaning(mention)
    if year is None or meant is None:
        return scores
    names, title = meant
    wanted = [frozenset(words(name)) - (SMALL_WORDS if title == "" else frozenset()) for name in names]
    row = mention["row"].lower()
    budget = title == OBLIGATIONS
    if budget and (kind := next((word for word in ("continuing", "current") if word in row), "")):
        wanted = [name | {kind} for name in wanted]
    column = next((COLUMNS[word] for word in words(row) if word in COLUMNS), "") if budget else "obligation"
    for place, text in enumerate(report["cells"]):
        statement, caption, lineYear, fund, *measure = text.split(" | ")
        offered = frozenset(words(caption))
        alike = max(likeness(name, offered, weights) for name in wanted)
        if not alike:
            continue
        fits = bool(measure) and measure[0] in (column, BUDGET_COLUMNS.get(column))
        home = statement == title or (budget and statement == "budget and actual")
        scores[place] = alike + 0.3 * (lineYear == year) + 0.15 * home + FUND_POINTS.get(fund, 0.0) + (0.2 if budget else 0.05) * fits
    return scores


def is_headline(mention):
    if mention["count"] < TABLE_AMOUNTS and not listed_meaning(text_before(mention)):
        return False
    meant = meaning(mention)
    return meant is not None and meant != PROPERTY and meant[1] in (POSITION, PERFORMANCE)


def choose(mention, report, weights):
    best, sure = decide(SHARPNESS * scores_of(mention, report, weights), SHARPNESS * NOTHING, report["groups"])
    isSafe = best is not None and is_headline(mention) and report["cells"][best].split(" | ")[2] == year_of(mention)
    return best, sure if isSafe else sure * UNSAFE


def score(part):
    mentions, reports = load(part)
    weights = rarity(reports)
    folder = ROOT / "scores"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"rules-{part}.jsonl").open("w", encoding="utf8", newline="\n") as stream:
        for mention in mentions:
            best, sure = choose(mention, reports[mention["town"], mention["reportYear"]], weights)
            stream.write(json.dumps(dict(id=mention["id"], cell=best, sure=round(sure, 6))) + "\n")
    print(f"Rules scored {len(mentions)} amounts of the {part} towns")
