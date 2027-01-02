import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from threading import RLock

from sampaguita.core.auditHarness import ABSTAINED, REPAIRED, VERIFIED, AuditHarness, Task, parsed
from sampaguita.core.policy import load_policy
from sampaguita.core.shared import RESULTS, TRACES, read
from sampaguita.model.auditTools import SUMMARY, AuditTools, shown
from sampaguita.pdfReview.narrativeSearch import clean
from sampaguita.pdfReview.reportPassages import (
    EXACT,
    GAP,
    PICTURE,
    SCALED,
    TABLE,
    WRONG_YEAR,
    answer_form,
    exact_amounts,
    quote_problem,
    split_report,
    table_figures,
    tagged,
)

FOLDER = RESULTS / "restatementAudit"
PICTURES = FOLDER / "pictures.json"
BENCHMARK = FOLDER / "benchmark.json"
PROVINCE = "Cagayan"
EXPLAINED = "explained_in_summary"
NOT_DISCLOSED = "not_disclosed_in_summary"
UNGROUNDED = "ungrounded_abstained"
CHANGE, ERROR, ADVICE, OTHER = "explains_change", "states_error", "advises", "other"
AT_ONCE = 40
PICTURE_TOKENS = 2048
SHORT_REASON = 120
LONG_REASON = 400
NONE = "none"
ENOUGH_RIGHT = 13
CAUSE, AMOUNT, EFFECT, CAPTION = "documented cause", "amount match", "documented effect", "caption conflict"
LINKED = (CAUSE, AMOUNT, EFFECT, CAPTION)
CODE = ("sampaguita/pdfReview/restatementAudit.py", "sampaguita/pdfReview/reportPassages.py", "sampaguita/core/auditHarness.py", "reference/auditPolicy.json")
READING = """These are passages from the summary of an audit report on a town. Say for each passage what its words do:
- "explains_change": they say that an amount reported for an earlier year was changed, corrected, moved to another account or now differs from the earlier report, and why.
- "states_error": they say that an amount or a balance in the statements is wrong, has no support, does not agree with another record, or was left out, and nothing says that it was corrected. Errors that led to a correction are "explains_change".
- "advises": they only recommend what the town should do.
- "other": anything else, such as general information, results of the year, projects and purchases.
Judge only the words. In "reasoning", write at most ten words."""
WHY = """Some figures of {before} were printed with another amount in the report of {year}:
{lines}
Decide for each figure whether a passage says why it was changed.
- "explained": a passage says in its own words why this figure was changed.
- "not_disclosed": no passage says why. Words about another amount, another account or another year are not a reason, and neither is advice. A sentence that names one figure explains only that figure.
The note [DELTA_MATCH] means that the exact amount of the change stands in the passage. That alone is not a reason.
For "explained", give the passage and copy the words that say why. For "not_disclosed", give "none" and no quote."""
ALONE = """One passage from the summary of an audit report reads:
{quote}
In "matter", choose what these words, taken alone, say:
- "corrected": an amount of money that was reported earlier was changed, corrected, revised or regrouped afterwards, or no longer equals the earlier report.
- "still_open": an amount is unpaid, not liquidated, unsupported, missing or wrong, and nothing says that the reported amount was changed.
- "results": an amount grew, fell, or missed a target or a budget.
- "other": anything else, such as dates, counts and advice.
In "says_why", say whether the words also give the reason for it. In "reasoning", say in one short sentence what the words mean. In "confidence", say how sure you are of your answer, whichever it is."""
MATTERS = ("corrected", "still_open", "results", "other")
COPY = "Copy all the words on this page from top to bottom, exactly as they are printed. Leave out nothing and add nothing."


@dataclass(frozen=True)
class Report:
    town: str
    year: int
    passages: tuple
    unread: tuple
    readings: dict
    provenanceMode: str
    runs: tuple = ()


def fingerprint(lora=""):
    digest = hashlib.sha256(lora.encode())
    for name in CODE:
        digest.update(Path(name).read_bytes())
    return digest.hexdigest()[:12]


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()] if path.exists() else []


def bundles():
    groups = defaultdict(list)
    for row in read(TRACES / "revisions.csv"):
        groups[row["town"], int(row["year"])].append(row)
    return dict(groups)


class Evidence:
    def __init__(self, tools=None):
        self.tools = tools or AuditTools()
        self.sources = {(source.town, source.year): source for source in self.tools.sources.values() if source.kind == SUMMARY and source.province == PROVINCE}
        self.figures, self.gaps = table_figures(), defaultdict(list)
        for row in read(TRACES / "net_checks.csv"):
            if Decimal(row["residual"]):
                self.gaps[row["town"], int(row["year"])].append(Decimal(row["residual"]))
        self.pictures = json.loads(PICTURES.read_text(encoding="utf8")) if PICTURES.exists() else {}

    def pages(self, town, year):
        return self.tools.pages(self.sources[town, year])

    def picture_key(self, town, year, page):
        return f"{self.sources[town, year].sha256}:{page}"

    def blank_pages(self, town, year):
        return [page for page, text in self.pages(town, year).items() if not text]

    def passages(self, town, year, first=1):
        blank, pages = self.blank_pages(town, year), self.pages(town, year)
        found = split_report(pages, year, first)
        for page in blank:
            words = self.pictures.get(self.picture_key(town, year, page), {}).get("text", "")
            found += split_report({page: clean(words)}, year, first + len(found), (PICTURE,))
        unread = tuple(page for page in blank if not self.pictures.get(self.picture_key(town, year, page), {}).get("text"))
        return tuple(tagged(passage, self.figures[town, year], {}, self.gaps[town, year]) for passage in found), unread

    def read_pictures(self, server, reports):
        for town, year in sorted(set(reports)):
            for page in self.blank_pages(town, year):
                key = self.picture_key(town, year, page)
                if key in self.pictures:
                    continue
                image = self.tools.inspect_pdf_page_vision(town, year, page).image
                question = dict(role="user", content=[dict(type="text", text=COPY), dict(type="image_url", image_url=dict(url=image))])
                form = answer_form(SHORT_REASON, text=dict(type="string"))
                answer = parsed(server.grammar_completion([question], form, PICTURE_TOKENS)) or {}
                self.pictures[key] = dict(town=town, year=year, page=page, text=clean(answer.get("text", "")))
                PICTURES.parent.mkdir(parents=True, exist_ok=True)
                PICTURES.write_text(json.dumps(self.pictures, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
                yield f"picture of {town} {year}, page {page}"


def weakest(modes):
    modes = set(modes)
    return next((mode for mode in (ABSTAINED, REPAIRED) if mode in modes), VERIFIED)


class RestatementAudit:
    def __init__(self, server, evidence, folder=None):
        self.harness = AuditHarness(server, folder=folder or FOLDER / "traces")
        self.evidence = evidence
        self.lock = RLock()
        self.kept, self.locks = {}, defaultdict(RLock)

    def report(self, town, year):
        with self.lock:
            mine = self.locks[town, year]
        with mine:
            if (town, year) not in self.kept:
                self.kept[town, year] = self.read_report(town, year)
            return self.kept[town, year]

    def read_report(self, town, year):
        passages, unread = self.evidence.passages(town, year)
        readings, modes, runs = {}, [], []
        wanted = [passage for passage in passages if TABLE not in passage.tags]
        for start in range(0, len(wanted), AT_ONCE):
            part = wanted[start : start + AT_ONCE]
            fields = {passage.mark: dict(type="string", enum=[CHANGE, ERROR, ADVICE, OTHER]) for passage in part}
            document = "\n".join(f"[{passage.mark}] {passage.text}" for passage in part)
            found = self.harness.run(Task(READING, answer_form(SHORT_REASON, **fields), document))
            modes.append(found.provenanceMode)
            runs.append(found.runId)
            readings |= {mark: word for mark, word in (found.answer or {}).items() if mark in fields}
        for passage in wanted:
            if readings.get(passage.mark) == CHANGE:
                isConfirmed, again = self.says_why_alone(passage.text)
                runs.append(again.runId)
                modes.append(again.provenanceMode)
                readings[passage.mark] = CHANGE if isConfirmed else OTHER
        return Report(town, year, passages, unread, readings, weakest(modes), tuple(runs))

    def says_why_alone(self, quote):
        form = answer_form(SHORT_REASON, matter=dict(type="string", enum=list(MATTERS)), says_why=dict(type="boolean"))
        found = self.harness.run(Task(ALONE.format(quote=quote), form))
        answer = found.answer or {}
        return answer.get("matter") == MATTERS[0] and bool(answer.get("says_why")), found

    def ask_why(self, year, cases, passages, reasons):
        known = {passage.mark: passage for passage in passages if passage.mark in reasons}
        choice = dict(
            type="object",
            properties=dict(status=dict(type="string", enum=["explained", "not_disclosed"]), passageId=dict(type="string", enum=[*known, NONE]), quote=dict(type="string")),
            required=["status", "passageId", "quote"],
            additionalProperties=False,
        )

        def check(answer):
            for row in cases:
                given = answer[row["line"]]
                if given["status"] == "explained":
                    passage = known.get(given["passageId"])
                    problem = quote_problem(passage, given["quote"]) if passage else "An explained figure needs the passage that explains it."
                    if problem:
                        yield f"{row['line']}: {problem}"
                elif given["quote"].strip() or given["passageId"] != NONE:
                    yield f'{row["line"]}: a figure without a reason takes the passage "none" and an empty quote.'

        lines = "\n".join(f"- {row['line']}: {shown(Decimal(row['original']))} became {shown(Decimal(row['reprint']))}, a change of {shown(Decimal(row['delta']))}" for row in cases)
        question = WHY.format(before=year - 1, year=year, lines=lines)
        document = "\n".join(f"{passage.line()} (report of {passage.year})" for passage in passages)
        return self.harness.run(Task(question, answer_form(LONG_REASON, **{row["line"]: choice for row in cases}), document, check, deep=True), 2)

    def bundle(self, town, year, cases):
        reports = [self.report(town, fiscal) for fiscal in (year - 1, year)]
        changes = {row["id"]: Decimal(row["delta"]) for row in cases}
        readings, passages = {}, []
        for report in reports:
            for passage in report.passages:
                mark = f"P{len(passages) + 1}"
                readings[mark] = report.readings.get(passage.mark, "")
                again = tagged(replace(passage, mark=mark), set(), changes)
                passages.append(passage if TABLE in passage.tags else again)
                passages[-1] = replace(passages[-1], mark=mark)
        unread = [dict(year=report.year, page=page) for report in reports for page in report.unread]
        runs = [run for report in reports for run in report.runs]
        modes = [report.provenanceMode for report in reports]
        for passage in passages:
            if passage.matches and readings[passage.mark] != CHANGE:
                isReason, again = self.says_why_alone(passage.text)
                runs.append(again.runId)
                modes.append(again.provenanceMode)
                readings[passage.mark] = CHANGE if isReason else readings[passage.mark]
        related = {passage.mark: relation(passage, readings[passage.mark], isInWindow=True) for passage in passages if TABLE not in passage.tags}
        mode, answers = weakest(modes), {}
        reasons = {mark for mark, reading in readings.items() if reading == CHANGE}
        if reasons and mode != ABSTAINED:
            found = self.ask_why(year, cases, passages, reasons)
            runs.append(found.runId)
            mode, answers = weakest((mode, found.provenanceMode)), found.answer or {}
        known = {passage.mark: passage for passage in passages}
        lines = []
        for row in cases:
            given = answers.get(row["line"], {})
            status, source = NOT_DISCLOSED, {}
            if mode == ABSTAINED:
                status = UNGROUNDED
            elif given.get("status") == "explained":
                status = EXPLAINED
                source = cited(known[given["passageId"]]) | dict(quote=given["quote"])
            elif unread:
                status = UNGROUNDED
            lines.append(dict(id=row["id"], line=row["line"], delta=row["delta"], status=status, source=source, arithmetic=row["checks"]))
        links = [cited(known[mark]) | dict(relation=kind) for mark, kind in related.items() if kind in LINKED]
        return dict(id=f"{town} {year}", town=town, year=year, lines=lines, related=links, unread=unread, passages=len(passages), provenanceMode=mode, runs=runs)

    def reviewed(self, row, cases):
        town, year = row["town"], int(row["publication"])
        report, span = self.report(town, year), range(int(row["from_page"]), int(row["to_page"]) + 1)
        anchor = clean(row["anchor"]).casefold()
        changes = {case["id"]: Decimal(case["delta"]) for case in cases}
        window = {case["id"]: year in (int(case["year"]) - 1, int(case["year"])) for case in cases}
        found = []
        for passage in report.passages:
            isThere = passage.fromPage in span or passage.toPage in span
            if isThere and anchor in clean(passage.text).casefold() and (anchor or PICTURE in passage.tags):
                passage = passage if TABLE in passage.tags else tagged(passage, set(), changes)
                isInWindow = any(window[name] for name in passage.matches)
                found.append((relation(passage, report.readings.get(passage.mark, ""), isInWindow), passage, report.readings.get(passage.mark, "")))
        isUnread = not anchor and bool(set(report.unread) & set(span))
        decision = "not read" if isUnread or not found or report.provenanceMode == ABSTAINED else min((kind for kind, *_ in found), key=strength)
        places = [cited(passage) | dict(reading=reading, relation=kind) for kind, passage, reading in found]
        return dict(town=town, publication=year, scope=row["scope"], decision=decision, expected=row["decision"], found=places, provenanceMode=report.provenanceMode)


def strength(kind):
    return LINKED.index(kind) if kind in LINKED else len(LINKED) + (kind == "different subject")


def cited(passage):
    return dict(passageId=passage.mark, report=passage.year, fromPage=passage.fromPage, toPage=passage.toPage, tags=list(passage.tags), text=passage.text)


def relation(passage, reading, isInWindow):
    if WRONG_YEAR in passage.tags:
        return CAPTION
    if EXACT in passage.tags or SCALED in passage.tags:
        if not isInWindow:
            return "different period"
        return CAUSE if reading == CHANGE else AMOUNT
    if reading == CHANGE:
        return CAUSE
    if GAP in passage.tags and reading == ERROR:
        return EFFECT
    if reading == ADVICE:
        return "recommendation"
    if reading == ERROR and any(exact_amounts(passage.text)):
        return "different amount"
    return "different subject"


def conclusion(decision):
    return decision if decision in LINKED or decision == "not read" else "no link"


def score_against_review(answers):
    right = [answer for answer in answers if conclusion(answer["decision"]) == conclusion(answer["expected"])]
    linked = [answer for answer in answers if answer["expected"] in LINKED]
    quoted = [place for answer in answers for place in answer["found"]]
    record = dict(
        cases=len(answers),
        right=len(right),
        same_word=sum(answer["decision"] == answer["expected"] for answer in answers),
        linked=len(linked),
        linked_found=sum(answer in right for answer in linked),
        false_links=sum(answer["decision"] in LINKED and answer["expected"] not in LINKED for answer in answers),
        not_read=sum(answer["decision"] == "not read" for answer in answers),
        passages=len(quoted),
    )
    isPassed = record["right"] >= ENOUGH_RIGHT and record["linked_found"] == record["linked"] and not record["false_links"]
    return record | dict(passed=isPassed)


def side_by_side(server, path, answerOf, items):
    known = {record["id"]: record for record in read_lines(path)}
    waiting = [item for item in items if item[0] not in known]
    path.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(server.settings.get("questionsAtOnce", 1)) as pool, path.open("a", encoding="utf8", newline="\n") as stream:
        running = [pool.submit(answerOf, *item[1:]) for item in waiting]
        try:
            for finished in as_completed(running):
                record = finished.result()
                known[record["id"]] = record
                stream.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
                stream.flush()
                yield record
        finally:
            pool.shutdown(cancel_futures=True)


def all_path(lora=""):
    return FOLDER / f"bundles.{fingerprint(lora)}.jsonl"


def audit_all(server, evidence, lora=""):
    audit = RestatementAudit(server, evidence)
    items = [(f"{town} {year}", town, year, cases) for (town, year), cases in sorted(bundles().items())]
    return side_by_side(server, all_path(lora), audit.bundle, items)


def summary_of(records):
    lines = [line for record in records for line in record["lines"]]
    return dict(
        bundles=len(records),
        revisions=len(lines),
        statuses=dict(Counter(line["status"] for line in lines)),
        related=dict(Counter(link["relation"] for record in records for link in record["related"])),
        provenanceMode=dict(Counter(record["provenanceMode"] for record in records)),
        unread_pages=sum(len(record["unread"]) for record in records),
    )


def reviewed_reports():
    return [(row["town"], int(row["publication"])) for row in read(TRACES / "review.csv")]


def bundle_reports():
    return [(town, fiscal) for town, year in bundles() for fiscal in (year - 1, year)]


def benchmark(server, evidence, lora=""):
    audit, groups = RestatementAudit(server, evidence), defaultdict(list)
    for (town, _), cases in bundles().items():
        groups[town] += cases
    rows = read(TRACES / "review.csv")
    with ThreadPoolExecutor(server.settings.get("questionsAtOnce", 1)) as pool:
        answers = list(pool.map(lambda row: audit.reviewed(row, groups[row["town"]]), rows))
    record = dict(score=score_against_review(answers), policySha256=load_policy().policySha256, code=fingerprint(lora), adapter=lora, cases=answers)
    target = BENCHMARK.with_name(f"benchmark-{lora}.json") if lora else BENCHMARK
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return record
