import json
import re
from collections import defaultdict
from decimal import Decimal
from types import SimpleNamespace

import pytest

from sampaguita.core.auditHarness import ABSTAINED, VERIFIED
from sampaguita.core.shared import TRACES, read
from sampaguita.model.auditTools import SUMMARY, AuditTools
from sampaguita.pdfReview import restatementAudit
from sampaguita.pdfReview.reportPassages import (
    EXACT,
    GAP,
    SCALED,
    TABLE,
    WRONG_YEAR,
    exact_amounts,
    pieces,
    quote_problem,
    split_report,
    tagged,
)
from sampaguita.pdfReview.restatementAudit import (
    ADVICE,
    AMOUNT,
    CAPTION,
    CAUSE,
    CHANGE,
    EFFECT,
    ERROR,
    EXPLAINED,
    NOT_DISCLOSED,
    OTHER,
    UNGROUNDED,
    Evidence,
    RestatementAudit,
    relation,
    score_against_review,
)

TABLE_LINE = "Particulars 2001 2000 Increase Total Assets 900.50 700.25 200.25 Total Liabilities 300.10 250.20 49.90"
PLAIN = "The town lies between two rivers and has twelve barangays."
REASON = "The balance of receivables for 2000 was raised by P5,000.75 because collections had been recorded twice."
QUOTE = "was raised by P5,000.75 because collections had been recorded twice"


def only(text, year=2001):
    (passage,) = split_report({1: text}, year)
    return passage


def test_no_character_is_lost_when_reports_are_split():
    recorded = {(row["town"], int(row["year"])) for row in read(TRACES / "revisions.csv")}
    if not recorded or not any(source.kind == SUMMARY and source.path.exists() for source in AuditTools().sources.values()):
        pytest.skip("The Executive Summaries are not on this computer.")
    evidence = Evidence(AuditTools())
    for town, year in {(town, year - age) for town, year in recorded for age in (0, 1)}:
        pages = {page: text for page, text in evidence.pages(town, year).items() if text}
        found = split_report(pages, year)
        assert "".join(passage.raw for passage in found) == " ".join(pages.values())
        assert all(passage.fromPage <= passage.toPage and passage.fromPage in pages for passage in found)


def test_sentences_end_at_sentences_and_not_at_abbreviations_or_initials():
    text = "The Mayor, Hon. Ana B. Cruz, signed it under Sec. 5 of the rules. The Treasurer did not sign it at all. 2. Records were late by two months."
    assert [text[start:end].strip() for start, end in pieces(text)] == [
        "The Mayor, Hon. Ana B. Cruz, signed it under Sec. 5 of the rules.",
        "The Treasurer did not sign it at all.",
        "2. Records were late by two months.",
    ]


def test_a_sentence_that_runs_over_two_pages_knows_both():
    first, second = split_report({3: PLAIN + " The transfer of the fund was not", 4: "recorded in the books of the town."}, 2001)
    assert (first.fromPage, first.toPage, second.fromPage, second.toPage) == (3, 3, 3, 4)


@pytest.mark.parametrize("text", ["as required by Sections 182, 187, 189 of the Code", "under Section 305 and Articles 454, 455 thereof", "contrary to Circular No. 97,002 of the office"])
def test_numbers_of_laws_are_never_amounts(text):
    assert not list(exact_amounts(text))


def test_amounts_of_the_change_are_marked_and_the_table_itself_is_not():
    figures = {Decimal(amount) for amount in ("900.50", "700.25", "300.10", "250.20")}
    changes = {"case": Decimal("-5000.75"), "small": Decimal("200.25")}
    assert tagged(only(TABLE_LINE), figures, changes).tags == (TABLE,)
    assert tagged(only(REASON), figures, changes).tags == (EXACT,) and tagged(only(REASON), figures, changes).matches == ("case",)
    assert tagged(only(REASON), figures, {}, [Decimal("5000.75")]).tags == (GAP,)
    assert not tagged(only("A difference of P1.00 was found between both of the ledgers."), figures, {"peso": Decimal("1.00")}).tags


@pytest.mark.parametrize("written,isClose", [("16.736 million", True), ("16.7 million", True), ("16.74 million", True), ("16.735 million", False), ("16 million", False)])
def test_rounded_amounts_match_only_within_their_own_rounding(written, isClose):
    passage = tagged(only(f"Receivables of P{written} were recorded in the wrong year by the office."), set(), {"case": Decimal("16736210.55")})
    assert (SCALED in passage.tags) == isClose


def test_a_caption_that_names_the_wrong_year_is_found():
    assert WRONG_YEAR in tagged(only("The highlights, with comparative figures for CY 2001, are shown in this table:"), set(), {}).tags
    assert not tagged(only("The highlights, with comparative figures for CY 2000, are shown in this table:"), set(), {}).tags


def marked(*tags):
    return SimpleNamespace(tags=tags, text="P1,234.50 was found")


@pytest.mark.parametrize(
    "tags,reading,isInWindow,expected",
    [
        ((EXACT,), OTHER, True, AMOUNT),
        ((EXACT,), CHANGE, True, CAUSE),
        ((EXACT,), CHANGE, False, "different period"),
        ((SCALED,), ERROR, False, "different period"),
        ((GAP,), ERROR, False, EFFECT),
        ((GAP,), OTHER, False, "different subject"),
        ((WRONG_YEAR,), OTHER, False, CAPTION),
        ((), ERROR, False, "different amount"),
        ((), ADVICE, False, "recommendation"),
        ((), OTHER, False, "different subject"),
    ],
)
def test_arithmetic_and_reading_together_decide_what_a_passage_is(tags, reading, isInWindow, expected):
    assert relation(marked(*tags), reading, isInWindow) == expected


def test_a_quote_must_stand_in_its_own_passage():
    passage = only(REASON)
    assert not quote_problem(passage, QUOTE)
    assert "not in P1" in quote_problem(passage, "was raised because of a storm that hit the town")
    assert "too short" in quote_problem(passage, "P5,000.75")
    assert "table" in quote_problem(tagged(only(TABLE_LINE), {Decimal("900.50"), Decimal("700.25")}, {}), "Total Assets 900.50 700.25")


class Reader:
    settings = dict(ctxSize=16384, questionsAtOnce=2)

    class Refused(Exception):
        pass

    def __init__(self, readings=(), why=(), isConfirmed=True, matter="corrected"):
        self.readings, self.why, self.isConfirmed, self.matter, self.seen = dict(readings), list(why), isConfirmed, matter, []

    def grammar_completion(self, messages, schema, maxTokens=0):
        text = "\n".join(message["content"] for message in messages if isinstance(message["content"], str))
        self.seen.append(text)
        fields = [name for name in schema["properties"] if name not in ("reasoning", "confidence")]
        if "says_why" in fields:
            answer = dict(matter=self.matter, says_why=self.isConfirmed)
        elif re.fullmatch(r"P\d+", fields[0]):
            shown = dict(re.findall(r"(?m)^\[(P\d+)\] (.*)$", text))
            answer = {mark: self.readings.get(shown[mark], OTHER) for mark in fields}
        else:
            answer = self.why.pop(0)
        return self.reply(json.dumps(dict(reasoning="read", confidence=0.99) | answer))

    def thinking_tool_step(self, messages, tools=(), budget=None):
        return self.reply("I looked at every passage.")

    def reply(self, content):
        return dict(content=content, reasoning="thinking", toolCalls=[], finish="stop", usage={}, timings={})


class Reports:
    def __init__(self, pages, gaps=()):
        self.written, self.pictures = pages, {}
        self.figures, self.gaps = defaultdict(lambda: {Decimal(amount) for amount in ("900.50", "700.25", "300.10")}), defaultdict(lambda: list(gaps))

    blank_pages = Evidence.blank_pages
    passages = Evidence.passages

    def pages(self, town, year):
        return self.written[year]

    def picture_key(self, town, year, page):
        return f"{year}:{page}"


CASE = dict(id="A 2001 assets", town="A", year="2001", line="assets", original="100.00", reprint="5100.75", delta="5000.75", checks="")


def audited(tmp_path, server, pages):
    return RestatementAudit(server, Reports(pages), tmp_path).bundle("A", 2001, [CASE])


def answered(status="explained", passageId="P2", quote=QUOTE):
    return dict(assets=dict(status=status, passageId=passageId, quote=quote))


def test_a_reason_counts_only_with_its_words_and_a_second_look(tmp_path):
    pages = {2000: {1: PLAIN}, 2001: {1: REASON + " " + TABLE_LINE}}
    readings = {REASON: CHANGE}
    line = audited(tmp_path, Reader(readings, [answered()]), pages)["lines"][0]
    assert line["status"] == EXPLAINED and line["source"]["quote"] == QUOTE and line["source"]["report"] == 2001
    record = audited(tmp_path, Reader(readings, [answered("not_disclosed", "none", "")], isConfirmed=False), pages)
    assert record["lines"][0]["status"] == NOT_DISCLOSED and [link["relation"] for link in record["related"]] == [AMOUNT]


def test_a_matching_amount_is_looked_at_again_and_only_confirmed_passages_can_be_named(tmp_path):
    pages = {2000: {1: PLAIN}, 2001: {1: REASON + " " + TABLE_LINE}}
    server = Reader({}, [answered()])
    assert audited(tmp_path, server, pages)["lines"][0]["status"] == EXPLAINED
    alone = [text for text in server.seen if "what these words, taken alone, say" in text]
    assert len(alone) == 1 and REASON in alone[0]
    refused = Reader({REASON: CHANGE}, [answered(passageId="P1", quote=PLAIN)] * 3)
    assert audited(tmp_path, refused, pages)["lines"][0]["status"] == UNGROUNDED


def test_a_changed_count_that_fails_the_second_look_is_never_linked(tmp_path):
    words = "The number of finished projects was corrected from five to seven because of a typing mistake."
    record = audited(tmp_path, Reader({words: CHANGE}, isConfirmed=False), {2000: {1: PLAIN}, 2001: {1: words}})
    assert record["lines"][0]["status"] == NOT_DISCLOSED and not record["related"]


def test_a_reason_for_something_that_was_never_corrected_is_not_a_reason(tmp_path):
    words = "Cash advances of P5,000.75 were still unliquidated because officers did not submit their reports."
    record = audited(tmp_path, Reader({words: CHANGE}, matter="still_open"), {2000: {1: PLAIN}, 2001: {1: words}})
    assert record["lines"][0]["status"] == NOT_DISCLOSED


def test_invented_reasons_are_sent_back_and_then_given_up(tmp_path):
    pages = {2000: {1: PLAIN}, 2001: {1: REASON + " " + TABLE_LINE}}
    invented = answered(quote="the former treasurer confessed to changing the amount")
    record = audited(tmp_path, Reader({REASON: CHANGE}, [invented, invented, invented]), pages)
    assert record["lines"][0]["status"] == UNGROUNDED and record["provenanceMode"] == ABSTAINED
    repaired = audited(tmp_path, Reader({REASON: CHANGE}, [invented, answered("not_disclosed", "none", "")]), pages)
    assert repaired["lines"][0]["status"] == NOT_DISCLOSED and repaired["provenanceMode"] == "llm_repaired_verified"


def test_silence_is_said_plainly_and_the_table_is_never_read_as_a_reason(tmp_path):
    server = Reader()
    record = audited(tmp_path, server, {2000: {1: PLAIN}, 2001: {1: PLAIN + " " + TABLE_LINE}})
    assert record["lines"][0]["status"] == NOT_DISCLOSED and record["provenanceMode"] == VERIFIED and not record["related"]
    assert not any("900.50" in text for text in server.seen)


def test_a_page_nobody_could_read_leaves_the_question_open(tmp_path):
    record = audited(tmp_path, Reader(), {2000: {1: PLAIN, 2: ""}, 2001: {1: PLAIN}})
    assert record["lines"][0]["status"] == UNGROUNDED and record["unread"] == [dict(year=2000, page=2)]


def test_the_score_counts_false_links_and_missed_ones():
    def case(decision, expected):
        return dict(decision=decision, expected=expected, found=[])

    right = [case(AMOUNT, AMOUNT), case(EFFECT, EFFECT), case("recommendation", "different subject")] + [case("different amount", "different amount")] * 12
    assert score_against_review(right)["passed"] and score_against_review(right)["same_word"] == 14
    assert not score_against_review([*right[1:], case("different subject", AMOUNT)])["passed"]
    assert not score_against_review([*right[:-1], case(CAUSE, "different amount")])["passed"]
    assert score_against_review([*right[:-1], case("not read", "different subject")])["not_read"] == 1


def test_every_reviewed_passage_is_found_in_its_report():
    rows = read(TRACES / "review.csv")
    evidence = Evidence()
    if not evidence.sources or not all(evidence.sources[row["town"], int(row["publication"])].path.exists() for row in rows):
        pytest.skip("The Executive Summaries are not on this computer.")
    groups = restatementAudit.bundles()
    assert len(rows) == 15 and len(groups) == 66 and sum(map(len, groups.values())) == 117
    for row in rows:
        passages, unread = evidence.passages(row["town"], int(row["publication"]))
        span = range(int(row["from_page"]), int(row["to_page"]) + 1)
        anchor = row["anchor"].casefold()
        isFound = any(anchor in passage.text.casefold() and {passage.fromPage, passage.toPage} & set(span) for passage in passages)
        assert isFound if anchor else unread or passages
