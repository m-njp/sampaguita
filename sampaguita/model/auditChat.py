import re
from pathlib import Path

from sampaguita.core.auditHarness import ABSTAINED, AuditHarness, Task, amounts_in
from sampaguita.core.policy import load_policy
from sampaguita.core.shared import CACHE, SUMMARIES, read, sha
from sampaguita.model.auditTools import (
    STATEMENTS,
    SUMMARY,
    AuditTools,
    Source,
    ToolProblem,
    definitions,
    shown,
)
from sampaguita.pdfReview.narrativeSearch import clean
from sampaguita.pdfReview.reportPassages import SHORTEST, answer_form

FOLDER = CACHE / "traces"
REMEMBERED = 3
LONG_REASON = 300
LONGEST_ANSWER = 900
MOST_SOURCES = 4
ARITHMETIC = ("compute_and_verify_cells", "inspect_account_and_deltas")
NOT_FOUND = "I found no answer in the files. That does not prove that there is none."
SOURCE_LABEL = re.compile(r"^[^\"“:]*Executive Summary[^\"“:]*:\s*")
CELL_SOURCE = re.compile(r"(?P<sheet>.+)!\$?(?P<cell>[A-Z]{1,3}\$?\d{1,5})")
NO_ANSWER = "No answer passed the checks, so none is given."
TALK = """You answer questions of an auditor about the reports of {town}, {province}, mainly the report of {year}. Use the tools to look things up before you answer.
In "answer", reply in plain sentences. Name only amounts that the tools showed. Every sum or difference comes from compute_and_verify_cells.
In "sources", list what the answer rests on. Each source is either a cell with its sheet, as the tools print it, in the form "{town} {year}:sheet!cell", or words copied exactly from a passage or a summary line. A tool is never a source: for a sum or difference, list the cells it was made from.
If the files do not settle the question, set "settled" to false and say what is missing.
The document already holds the list of sheets and the main figures, so do not ask for them again. Position sheets hold assets, liabilities and equity. Performance sheets hold income and expenses. The Executive Summary holds what the auditors wrote; search_audit_passages finds it."""
MAIN_ACCOUNTS = ("cash", "surplus")


def resolve_target(target, year=None, town="", province=""):
    path = Path(target)
    if not path.suffix or not path.is_file():
        if path.suffix.lower() in (".xlsx", ".xlsm", ".xls", ".pdf"):
            raise ToolProblem(f"There is no file {target}.")
        return from_name(target, year, province)
    return from_file(path, year, town, province)


def from_name(name, year, province):
    tools = AuditTools()
    place = tools.place(name, province)
    years = sorted({key[2] for key in tools.sources if key[:2] == place})
    if year is not None and year not in years:
        raise ToolProblem(f"There is no report of {year} for {place[1]}. Years here: {years[0]} to {years[-1]}.")
    return tools, (*place, year or years[-1])


def from_file(path, year, town, province):
    from sampaguita.clues.newWorkbook import (
        SEALED,
        Unreadable,
        open_workbook,
        printed_place,
        printed_year,
        settle_place,
    )

    if any(part.lower().startswith(SEALED) for part in path.resolve().parts):
        raise ToolProblem("This folder is sealed for the blind test.")
    digest, tools = sha(path), AuditTools()
    for source in tools.sources.values():
        if source.sha256 == digest:
            return tools, (source.province, source.town, source.year)
    if path.suffix.lower() == ".pdf":
        return from_summary(path, digest, tools, year, town, province)
    try:
        sheets, raw = open_workbook(path)
        printedTown, printedProvince = printed_place(sheets)
        if not (town or printedTown):
            raise ToolProblem("No title names the town. Add --town and the name.")
        places = {(source.province, source.town) for source in tools.sources.values()}
        home = (*settle_place(town or printedTown, province or printedProvince, places), year or printed_year(sheets))
    except Unreadable as problem:
        raise ToolProblem(str(problem)) from None
    if not home[2]:
        raise ToolProblem("No title prints the year. Add --year and the year.")
    source = Source(*home, STATEMENTS, path, digest)
    return AuditTools((source,), home, {source: (sheets, raw)}), home


def from_summary(path, digest, tools, year, town, province):
    from sampaguita.clues.newWorkbook import Unreadable, settle_place
    from sampaguita.pdfReview.summaryTitle import printed_home
    from sampaguita.readers.pageText import UnreadablePdf, page_texts

    places = {(source.province, source.town) for source in tools.sources.values()}
    try:
        printedTown, printedYear = printed_home(page_texts(path), {place[1] for place in places})
        if not (town or printedTown):
            raise ToolProblem("The PDF does not clearly name its town. Add --town and the name.")
        if not (year or printedYear):
            raise ToolProblem("The PDF does not clearly name its year. Add --year and the year.")
        home = (*settle_place(town or printedTown, province, places), year or printedYear)
    except (Unreadable, UnreadablePdf) as problem:
        raise ToolProblem(str(problem)) from None
    return AuditTools((Source(*home, SUMMARY, path, digest),), home), home


class RememberedSums:
    Problem = ToolProblem

    def __init__(self, tools):
        self.tools, self.amounts = tools, set()

    def call(self, name, arguments):
        result = self.tools.call(name, arguments)
        if name in ARITHMETIC:
            self.amounts |= amounts_in(result.text)
        return result


class AuditChat:
    def __init__(self, server, tools, home, folder=FOLDER):
        self.tools, self.home, self.sums = tools, home, RememberedSums(tools)
        self.harness = AuditHarness(server, self.sums, definitions(), folder=folder)
        self.said = []

    def main_figures(self):
        province, town, year = self.home
        wanted = (*load_policy().highlightClassMap.values(), *MAIN_ACCOUNTS)
        for source in self.tools.reports(province, town, year):
            if source.kind == STATEMENTS:
                for account in wanted:
                    for sheet, caption, amounts in self.tools.account_lines(source, account):
                        told = ", ".join(f"{fiscal}={shown(value)} ({self.tools.label(source)}:{sheet}!{cell})" for fiscal, (value, cell) in sorted(amounts.items(), reverse=True))
                        yield f'{account}: "{caption.strip()}" {told}'
        summary = self.tools.sources.get((province, town, year, SUMMARY))
        path = SUMMARIES / "summary_lines.csv"
        for row in read(path) if summary and path.exists() else []:
            if row["sha256"] == summary.sha256 and row["raw"]:
                yield f"Executive Summary {year}, page {row['page']}, columns {row['header']}: {clean(row['raw'])}"

    def background(self):
        province, town, year = self.home
        lines = [self.tools.resolve_report_context(town, year, province).text, "Main figures:", *self.main_figures()]
        for question, answer in self.said[-REMEMBERED:]:
            lines.append(f"Earlier question: {question}\nYour earlier answer: {answer}")
        return "\n".join(lines)

    def located(self, source):
        if match := CELL_SOURCE.fullmatch(source.strip()):
            try:
                ((place, value),) = self.tools.readings(match["sheet"], match["cell"])
            except (ToolProblem, ValueError):
                return None
            return f"{place} = {shown(value)}"
        words = SOURCE_LABEL.sub("", clean(source)).strip("\"'“”. ")
        province, town, _ = self.home
        if len(words) < SHORTEST:
            return None
        for report in sorted(self.tools.sources.values(), key=lambda item: (item.town != town, item.province != province, -item.year)):
            if report.kind == SUMMARY and report.town == town and report.province == province:
                for page, text in self.tools.pages(report).items():
                    if words in clean(text):
                        return f'{town} {report.year}, Executive Summary page {page}: "{words}"'
        return None

    def check(self, answer):
        if not answer["answer"].strip():
            yield "The answer is empty."
        if answer["settled"] and not answer["sources"]:
            yield "A settled answer needs at least one source."
        for source in answer["sources"]:
            if self.located(source) is None:
                yield f"This source was not found in the reports: {source[:120]}. Give the cell with its sheet, or copy a longer piece of the words exactly."
        backed = self.sums.amounts.union(*(amounts_in(self.located(source) or "") for source in answer["sources"]))
        for amount in sorted(amounts_in(answer["answer"]) - backed):
            yield f"The amount {amount:,} belongs to none of your sources. Add its cell or quote, or leave it out."

    def ask(self, question):
        province, town, year = self.home
        sources = dict(type="array", items=dict(type="string"), maxItems=MOST_SOURCES)
        form = answer_form(LONG_REASON, settled=dict(type="boolean"), answer=dict(type="string", maxLength=LONGEST_ANSWER), sources=sources)
        task = Task(TALK.format(town=town, province=province, year=year), form, self.background(), self.check, deep=True, request=f"Question: {question}")
        found = self.harness.run(task, 2)
        answer = found.answer or {}
        isSettled = bool(answer.get("settled"))
        sources = [self.located(source) for source in answer.get("sources", [])] if isSettled else []
        text = answer["answer"] if isSettled else NOT_FOUND if answer else NO_ANSWER
        self.said.append((question, text))
        mode = found.provenanceMode if isSettled else ABSTAINED
        note = "" if isSettled else answer.get("answer", "")
        return dict(question=question, answer=text, settled=isSettled, note=note, sources=sources, provenanceMode=mode, runId=found.runId)


def spoken(reply):
    lines = [reply["answer"]]
    lines += [f"  What the model said about it, not checked: {reply['note']}"] if reply["note"] else []
    lines += [f"  {source}" for source in reply["sources"]]
    return "\n".join([*lines, f"  {reply['provenanceMode']}, trace {reply['runId']}"])
