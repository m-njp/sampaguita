import json
import os
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from sampaguita.clues import leadNarrator
from sampaguita.clues.leadNarrator import (
    KINDS,
    LeadNarrator,
    facts_of,
    figures_of_lead,
    filled,
    findings_of,
    passages_for,
    spoken,
)
from sampaguita.core.auditHarness import ABSTAINED, REPAIRED, SYMBOLIC, VERIFIED
from sampaguita.model import auditChat
from sampaguita.model.auditChat import AuditChat, resolve_target
from sampaguita.model.auditTools import (
    STATEMENTS,
    SUMMARY,
    AuditTools,
    ToolProblem,
    known_sources,
)
from sampaguita.pdfReview.summaryTitle import printed_home

SAID = "Receivables of P4,000.50 had no list of the people who owe the money."
ELSEWHERE = "The town planted nine hundred trees along the river this year."
FIGURES = dict(measure="amount", report_year=2001, caption="Receivables", sheet="Position")
LEAD = dict(
    statement="position",
    name="receivables",
    level="Unusual",
    clues=[dict(kind="far from expected", gap=4000.5, expected=1000.0, low=900.0, high=1100.0, printed=[FIGURES | dict(cell="D9", year=2000, amount=1000.0), FIGURES | dict(cell="C9", year=2001, amount=5000.5)])],
)
RECORD = dict(province="P", town="A", year=2001, level="Unusual", places=[LEAD])


class Writer:
    settings = dict(ctxSize=16384, questionsAtOnce=1)

    class Refused(Exception):
        pass

    def __init__(self, *answers, steps=()):
        self.answers, self.steps, self.seen = list(answers), list(steps), []

    def grammar_completion(self, messages, schema, maxTokens=0):
        self.seen.append("\n".join(str(message["content"]) for message in messages))
        answer = self.answers.pop(0)
        return self.reply(json.dumps(dict(reasoning="read", confidence=0.99) | answer))

    def thinking_tool_step(self, messages, tools=(), budget=None):
        return self.steps.pop(0) if self.steps else self.reply("I looked.")

    def reply(self, content, calls=()):
        return dict(content=content, reasoning="thinking", toolCalls=list(calls), finish="stop", usage={}, timings={})


def tools_with(pages):
    source = SimpleNamespace(province="P", town="A", year=2001, kind=SUMMARY)
    return SimpleNamespace(sources={("P", "A", 2001, SUMMARY): source}, pages=lambda _: pages)


def briefed(tmp_path, *answers, **options):
    server = Writer(*answers)
    narrator = LeadNarrator(server, tools_with({1: ELSEWHERE, 2: SAID}), tmp_path, **options)
    return narrator.brief(RECORD, LEAD), server


NOT_SAID = dict(passageId="none")
FOUND = dict(passageId="P2")


def written(brief="[F2] is far above [F1]."):
    return dict(brief=brief)


def test_every_kind_of_finding_has_its_sentence():
    kinds = {clue["kind"] for record in leadNarrator.saved_leads() for lead in record["places"] for clue in lead["clues"]}
    assert kinds <= set(KINDS)


def test_the_passage_with_the_exact_amount_is_always_shown():
    pages = {1: " ".join(f"The office kept list number {word} of receivables in good order this year." for word in "abcdefghijklmnopqrst"), 2: SAID.replace("Receivables", "Claims")}
    found = passages_for(tools_with(pages), RECORD, LEAD)
    assert len(found) == leadNarrator.MOST_PASSAGES and any("4,000.50" in passage.text for passage in found)


def test_a_brief_keeps_its_cell_its_quote_and_its_origin(tmp_path):
    brief, server = briefed(tmp_path, written(), FOUND, dict(same_matter=True))
    assert brief["provenanceMode"] == VERIFIED and brief["cell"] == "Position!C9 in the report of 2001"
    assert brief["brief"].startswith("Receivables (2001, Position!C9 in the report of 2001: 5,000.50) is far above Receivables (2000, Position!D9")
    assert brief["auditors"] == dict(quote=SAID, report=2001, page=2, isPicture=False)
    assert SAID in spoken(brief) and VERIFIED in spoken(brief) and len(server.seen) == 3
    assert SAID not in server.seen[0] and SAID in server.seen[1]


def test_words_about_another_account_are_not_attached(tmp_path):
    brief, _ = briefed(tmp_path, written(), FOUND, dict(same_matter=False))
    assert brief["auditors"] is None and brief["brief"]


@pytest.mark.parametrize(
    "wrong",
    [
        written(brief="[F2] rose by 7,777.25, which is unusual."),
        written(brief="[F2] in cell D9 was 5,000.50."),
        written(brief="[F2] is far above [F9]."),
        written(brief="The receivables are unusual."),
        written(brief="[F2] is higher than [F1] and also higher than"),
    ],
)
def test_invented_amounts_and_figures_are_sent_back(tmp_path, wrong):
    brief, server = briefed(tmp_path, wrong, written(), NOT_SAID)
    assert brief["provenanceMode"] == REPAIRED and brief["auditors"] is None
    assert "refused" in server.seen[1]


def test_a_brief_that_never_passes_shows_the_facts_instead(tmp_path):
    wrong = written(brief="[F1] was 7,777.25.")
    brief, _ = briefed(tmp_path, *[wrong] * 3, NOT_SAID)
    assert brief["provenanceMode"] == ABSTAINED and not brief["brief"] and "No brief passed" in spoken(brief)


def test_without_the_model_only_the_facts_are_told_and_it_says_so(tmp_path):
    brief, server = briefed(tmp_path, offlineNoLlm=True)
    assert brief["provenanceMode"] == SYMBOLIC and not server.seen and "5,000.50" in brief["brief"]
    assert facts_of(RECORD, LEAD)[1].endswith("It is 4,000.50 away from what is usual, which is 900.00 to 1,100.00.")


def test_the_writer_sees_comparisons_but_no_amounts_years_or_cells(tmp_path):
    shown = findings_of(RECORD, LEAD)
    assert "- [F2] is higher than [F1]" in shown and "- [F2] is higher than what is usual" in shown
    assert not any(re.search(r"\d", line.replace("[F1]", "").replace("[F2]", "")) for line in shown)
    _, server = briefed(tmp_path, written(), NOT_SAID)
    assert "5,000.50" not in server.seen[0] and "Position!C9" not in server.seen[0]


def test_money_that_moved_is_compared_with_what_is_usual_and_not_with_the_other_line():
    clue = LEAD["clues"][0] | dict(kind="money moved", expected=[2000.0, 3000.0])
    shown = findings_of(RECORD, LEAD | dict(clues=[clue]))
    assert shown[-2:] == ["- [F1] is lower than what is usual", "- [F2] is higher than what is usual"]


def test_a_named_figure_is_not_named_twice():
    figures = figures_of_lead(LEAD)
    once = "Receivables (2001, Position!C9 in the report of 2001: 5,000.50)"
    assert filled("Receivables [F2] stand out.", figures, RECORD) == f"{once} stand out."
    assert filled("[F2] stands out. Open [F2].", figures, RECORD) == f"{once} stands out. Open Position!C9 of 2001."


@pytest.fixture
def book(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Position"
    lines = ["Municipality of Testville", "Province of Nowhere", "Statement of Financial Position", "As of December 31, 2001"]
    for row, text in enumerate(lines, 1):
        sheet.cell(row, 1, text)
    sheet.cell(5, 2, 2001)
    for row, (caption, amount) in enumerate([("Cash and Cash Equivalents", 1000.5), ("Receivables", 2000.25), ("Total Assets", 3000.75)], 6):
        sheet.cell(row, 1, caption)
        sheet.cell(row, 2, amount)
    path = tmp_path / "book.xlsx"
    workbook.save(path)
    return path


@pytest.fixture
def chat(book, tmp_path):
    def start(server):
        tools, home = resolve_target(str(book), 2001, "Testville", "Nowhere")
        return AuditChat(server, tools, home, tmp_path / "traces")

    return start


CASH = "Testville 2001:Position!B6"


def told(answer, *sources, settled=True):
    return dict(settled=settled, answer=answer, sources=list(sources))


def looked():
    call = dict(id="call1", type="function", function=dict(name="inspect_sheet_window", arguments=json.dumps(dict(sheet="Position"))))
    return dict(content="", reasoning="thinking", toolCalls=[call], finish="tool_calls", usage={}, timings={})


def test_an_unknown_workbook_is_opened_by_its_own_titles(chat):
    talk = chat(Writer())
    assert talk.home == ("Nowhere", "Testville", 2001)
    assert [source.kind for source in talk.tools.reports(*talk.home)] == [STATEMENTS]


def test_an_answer_names_cells_that_are_read_again(chat):
    talk = chat(Writer(told("Cash was 1,000.50.", CASH), steps=[looked()]))
    reply = talk.ask("How much cash was there?")
    assert reply["provenanceMode"] == VERIFIED and reply["sources"] == ["Testville 2001:Position!B6 = 1,000.50"]
    assert "1,000.50" in auditChat.spoken(reply) and talk.said == [("How much cash was there?", "Cash was 1,000.50.")]


@pytest.mark.parametrize(
    "wrong",
    [
        told("Cash was 9,999.50.", CASH),
        told("Cash was 1,000.50."),
        told("Cash was 2,000.25.", CASH),
        told("Cash was 1,000.50.", "Testville 2001:Position!Z99"),
        told("Cash was 1,000.50.", "the auditors praised the treasurer for her work"),
        told("Cash was 1,000.50.", CASH, "compute_and_verify_cells result"),
    ],
)
def test_unsupported_answers_are_sent_back_and_then_withheld(chat, wrong):
    right = told("Cash was 1,000.50.", CASH)
    assert chat(Writer(wrong, right, steps=[looked()])).ask("How much cash?")["provenanceMode"] == REPAIRED
    reply = chat(Writer(wrong, wrong, wrong, steps=[looked()])).ask("How much cash?")
    assert reply["provenanceMode"] == ABSTAINED and reply["answer"] == auditChat.NO_ANSWER and not reply["sources"]


def test_the_label_the_tools_print_is_not_part_of_a_quote():
    told = 'Testville 2001, Executive Summary page 3: "The recorded roads, P8,000.50, have no list."'
    assert auditChat.SOURCE_LABEL.sub("", told).strip('"') == "The recorded roads, P8,000.50, have no list."
    assert auditChat.SOURCE_LABEL.sub("", "The audit covered: cash and property") == "The audit covered: cash and property"


def test_not_finding_something_is_never_called_verified(chat):
    reply = chat(Writer(told("The workbook does not name the treasurer.", settled=False))).ask("Who was the treasurer?")
    assert reply["provenanceMode"] == ABSTAINED and reply["answer"] == auditChat.NOT_FOUND
    assert "not checked: The workbook does not name" in auditChat.spoken(reply) and VERIFIED not in auditChat.spoken(reply)


def test_the_chat_starts_with_the_main_figures_and_their_cells(chat):
    shown = chat(Writer()).background()
    assert 'cash: "Cash and Cash Equivalents"' in shown and "1,000.50 (Testville 2001:Position!B6)" in shown


def test_the_next_question_knows_the_last_one(chat):
    server = Writer(told("It is not stated.", settled=False), told("Still not stated.", settled=False))
    talk = chat(server)
    talk.ask("Who was the treasurer?")
    talk.ask("And the year before?")
    assert "Earlier question: Who was the treasurer?" in server.seen[1] and "Earlier question" not in server.seen[0]


@pytest.mark.parametrize("name,expected", [("phase4-fresh-inputs/book.xlsx", "sealed"), ("missing.xlsx", "no file"), ("Nowhereville", "No report of that town")])
def test_sealed_missing_and_unknown_targets_are_refused(book, tmp_path, name, expected):
    target = tmp_path / name
    if expected == "sealed":
        target.parent.mkdir()
        target.write_bytes(book.read_bytes())
    with pytest.raises(ToolProblem, match=expected):
        resolve_target(str(target) if "." in name else name)


def test_peso_signs_can_be_printed_into_any_pipe():
    code = "from sampaguita.commands.auditCommands import print_every_letter as ready; ready(); print(chr(0x20B1))"
    told = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, env=os.environ | dict(PYTHONIOENCODING="cp1252"), check=True)
    assert told.stdout.decode("utf8").strip() == chr(0x20B1)


def pdf_of(path, *pages):
    parts = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    fonts = "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>"
    for lines in pages:
        text = "BT /F1 11 Tf 14 TL 40 780 Td " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
        parts.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] {fonts} /Contents {len(parts) + 2} 0 R >>")
        parts.append(f"<< /Length {len(text)} >>\nstream\n{text}\nendstream")
    kids = " ".join(f"{number} 0 R" for number in range(3, 3 + 2 * len(pages), 2))
    parts[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>"
    written, places = "%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(written))
        written += f"{number} 0 obj\n{part}\nendobj\n"
    table = "".join(f"{place:010d} 00000 n \n" for place in places)
    end = f"xref\n0 {len(parts) + 1}\n0000000000 65535 f \n{table}trailer\n<< /Size {len(parts) + 1} /Root 1 0 R >>\nstartxref\n{len(written)}\n%%EOF\n"
    path.write_bytes((written + end).encode("latin-1"))
    return path


TOLD = "The auditors found that Testville kept no list of its roads."
PRINTED = ["EXECUTIVE SUMMARY", "The Municipality of Testville is a coastal town.", "Testville has nine barangays.", "The audit covered Calendar Year 2001 of Testville.", TOLD]


def test_an_unknown_pdf_is_read_by_its_own_words(tmp_path):
    tools, home = resolve_target(str(pdf_of(tmp_path / "summary.pdf", PRINTED, [])))
    assert home == ("", "Testville", 2001)
    ((source),) = tools.reports(*home)
    assert source.kind == SUMMARY and source not in known_sources()
    assert "scanned pages without text: 2" in tools.resolve_report_context("Testville", 2001).text
    assert TOLD in tools.search_audit_passages("list of roads", "Testville").text
    assert tools.inspect_pdf_page_vision("Testville", 2001, 2).image.startswith("data:image/png;base64,")


def test_an_answer_may_quote_an_unknown_pdf(tmp_path):
    tools, home = resolve_target(str(pdf_of(tmp_path / "summary.pdf", PRINTED)))
    look = looked()
    look["toolCalls"][0]["function"] = dict(name="search_audit_passages", arguments=json.dumps(dict(query="list of roads", town="Testville")))
    reply = AuditChat(Writer(told("It kept no list of its roads.", TOLD), steps=[look]), tools, home, tmp_path / "traces").ask("What about the roads?")
    assert reply["provenanceMode"] == VERIFIED and reply["sources"] == [f'Testville 2001, Executive Summary page 1: "{TOLD.rstrip(".")}"']


def test_an_unknown_pdf_is_paired_with_the_workbook_of_the_same_report(tmp_path):
    workbook = next(source for source in known_sources() if source.kind == STATEMENTS and source.path.is_file() and source.province == "Cagayan")
    path = pdf_of(tmp_path / "summary.pdf", ["EXECUTIVE SUMMARY"])
    tools, home = resolve_target(str(path), workbook.year, workbook.town)
    assert home == (workbook.province, workbook.town, workbook.year)
    kinds = {source.kind: source for source in tools.reports(*home)}
    assert kinds[STATEMENTS] == workbook and kinds[SUMMARY].path == path
    assert not tools.has_recorded_summary(*home) and AuditTools().has_recorded_summary(*home)


@pytest.mark.parametrize("lines,options,problem", [(["Nothing here"], {}, "--town"), (["Nothing here"], dict(town="Testville"), "--year"), (None, {}, "could not be opened")])
def test_a_pdf_that_does_not_say_enough_is_not_guessed(tmp_path, lines, options, problem):
    path = tmp_path / "summary.pdf"
    path.write_bytes(b"%PDF-1.4 something else") if lines is None else pdf_of(path, lines)
    with pytest.raises(ToolProblem, match=problem):
        resolve_target(str(path), **options)


def test_a_sealed_pdf_stays_closed(tmp_path):
    folder = tmp_path / "phase4-fresh-inputs"
    folder.mkdir()
    with pytest.raises(ToolProblem, match="sealed"):
        resolve_target(str(pdf_of(folder / "summary.pdf", PRINTED)), 2001, "Testville")


def test_a_neighbouring_town_is_not_taken_for_the_town_of_the_report():
    pages = {1: "The Municipality of Otherville lies north of it. December 31, 2001. Visitors pass Otherville."}
    assert printed_home(pages, set()) == ("", 2001)
    even = {1: " ".join(["Municipality of Northtown and Municipality of Southtown."] * 5)}
    assert printed_home(even, set()) == ("", None)
