import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import lru_cache

from sampaguita.core.policy import load_policy
from sampaguita.core.shared import SUMMARIES, read
from sampaguita.pdfReview.narrativeSearch import CAPTION, SCALE, amounts, clean

TABLE = "SUMMARY_TABLE"
EXACT = "DELTA_MATCH"
SCALED = "APPROX_SCALED_MATCH"
GAP = "GAP_MATCH"
WRONG_YEAR = "YEAR_CONFLICT"
PICTURE = "READ_FROM_PICTURE"
SHORTEST = 25
FEWEST_TABLE_FIGURES = 2
BREAK = re.compile(
    r"(?<=[.:;!?”])\s+(?=[\"“‘(]?[A-Z₱•])"
    r"|\s+(?=(?:II|III|IV|VI{1,3}|IX|X)\.\s?[A-Z][a-z])"
    r"|(?<=[.:;!?”)%\d])\s+(?=[A-Z]\.\s?[A-Z][a-z])"
    r"|\s+(?=(?:\d{1,2}[.)]|\(?[a-z]\)|[a-z]\.)\s+[A-Z(])"
)
NOT_AN_END = re.compile(
    r"\(?(?:\d{1,2}|[A-Za-z]|[IVX]{1,4})[.)]|(?:[A-Z]\.){2,}|(?:Nos?|Secs?|Arts?|Hon|Engr|Mrs?|Ms|Dr|Sta|Sto|St|Jr|Sr|vs|Inc|Brgy|Bgy|Gov|Atty)\.", re.IGNORECASE
)
LEGAL = re.compile(r"\b(?:sections?|secs?\.?|articles?|arts?\.?|rules?|items?|nos?\.?|circulars?|paragraphs?|pars?\.?|chapters?)[\s\d,.&()-]*(?:and\s*)?$", re.IGNORECASE)
LEGAL_REACH = 60
ROUNDED = re.compile(r"(?<![\d,.])(\d{1,3}(?:,\d{3})+|\d+)\.(\d{1,4})\s*(thousand|million|billion)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Passage:
    mark: str
    year: int
    fromPage: int
    toPage: int
    raw: str
    tags: tuple = ()
    matches: tuple = ()

    @property
    def text(self):
        return self.raw.strip()

    def line(self):
        tags = "".join(f" [{tag}]" for tag in self.tags)
        return f"[{self.mark}]{tags} {'' if TABLE in self.tags else self.text}".rstrip()


def answer_form(longest, **fields):
    fields = dict(reasoning=dict(type="string", maxLength=longest)) | fields | dict(confidence=dict(type="number", minimum=0, maximum=1))
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def pieces(text):
    cuts = [0]
    for match in BREAK.finditer(text):
        before = text[text.rfind(" ", 0, match.start()) + 1 : match.start()]
        if not NOT_AN_END.fullmatch(before):
            cuts.append(match.end())
    cuts = [cut for cut in cuts if cut < len(text)] + [len(text)]
    out, start = [], 0
    for end in cuts[1:]:
        if len(text[start:end].strip()) >= SHORTEST:
            out.append((start, end))
            start = end
    if start < len(text):
        out = [*out[:-1], (out[-1][0], len(text))] if out else [(start, len(text))]
    return out


def split_report(pages, year, first=1, tags=()):
    read = {page: text for page, text in sorted(pages.items()) if text}
    starts, text = [], ""
    for words in read.values():
        text += " " if text else ""
        starts.append(len(text))
        text += words
    numbers = list(read)
    return [
        Passage(f"P{first + position}", year, numbers[bisect_right(starts, start) - 1], numbers[bisect_right(starts, end - 1) - 1], text[start:end], tuple(tags))
        for position, (start, end) in enumerate(pieces(text))
    ]


@lru_cache(maxsize=1)
def table_figures():
    figures = defaultdict(set)
    for row in read(SUMMARIES / "summary_lines.csv") if (SUMMARIES / "summary_lines.csv").exists() else []:
        figures[row["town"], int(row["year"])] |= {abs(Decimal(row[side])) for side in ("current", "prior") if row[side] and Decimal(row[side])}
    return figures


def exact_amounts(text):
    for match, value in amounts(text):
        isLegal = not match[2] and LEGAL.search(text[max(0, match.start() - LEGAL_REACH) : match.start()])
        if not match[3] and not isLegal:
            yield value


def rounded_amounts(text):
    for match in ROUNDED.finditer(text):
        scale = SCALE[match[3].lower()]
        value = Decimal(f"{match[1].replace(',', '')}.{match[2]}") * scale
        yield value, Decimal(scale) / 10 ** len(match[2]) / 2


def tagged(passage, figures, changes, gaps=()):
    found, rounded = set(exact_amounts(passage.text)), list(rounded_amounts(passage.text))
    tags = [WRONG_YEAR] if any(int(match[1]) != passage.year - 1 for match in CAPTION.finditer(passage.text)) else []
    if len(found & figures) >= FEWEST_TABLE_FIGURES:
        return replace(passage, tags=tuple(dict.fromkeys((*passage.tags, *tags, TABLE))))
    smallest = load_policy().tolerances["summaryPesos"]
    large = {name: abs(change) for name, change in changes.items() if abs(change) > smallest}
    exact = [name for name, change in large.items() if change in found]
    close = [name for name, change in large.items() if name not in exact and any(abs(value - change) <= half for value, half in rounded)]
    tags += [EXACT] * bool(exact) + [SCALED] * bool(close)
    tags += [GAP] * any(abs(gap) > smallest and abs(gap) in found for gap in gaps)
    return replace(passage, tags=tuple(dict.fromkeys((*passage.tags, *tags))), matches=(*exact, *close))


def quote_problem(passage, quote):
    words = clean(quote)
    if TABLE in passage.tags:
        return f"{passage.mark} is the table of figures itself. It gives no reasons."
    if len(words) < SHORTEST:
        return f"The quote from {passage.mark} is too short. Copy the words of the passage that say it."
    if words not in clean(passage.text):
        return f"The quote is not in {passage.mark}. Copy its words exactly."
    return ""
