import hashlib
import json
import re
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from sampaguita.clues.leads import OUT as LEADS
from sampaguita.clues.newWorkbook import key_of
from sampaguita.core.auditHarness import AuditHarness, Task
from sampaguita.core.shared import RESULTS
from sampaguita.model.auditTools import SUMMARY, shown, words_of
from sampaguita.pdfReview.reportPassages import (
    EXACT,
    PICTURE,
    TABLE,
    answer_form,
    split_report,
    table_figures,
    tagged,
)

FOLDER = RESULTS / "leadBriefs"
MOST_PASSAGES = 14
SHORTEST_PASSAGE = 60
MOST_PRINTED = 4
MOST_CLUES = 2
LONGEST_BRIEF = 420
SHORT_REASON = 160
NONE = "none"
REFERENCE = re.compile(r"\[(F\d+)\]")
NUMBERING = re.compile(r"^(?:\d{1,2}|[A-Za-z]|[IVX]{1,4})[.)]\s*")
KINDS = {
    "far from expected": "The amount is far from what this town's other years and towns of its size suggest.",
    "last year changed": "The report prints another amount for the year before than that year's own report.",
    "pages disagree": "Two pages of the same report give different amounts for the same thing.",
    "property not explained": "Property grew or shrank by more than purchases and depreciation explain.",
    "over the budget": "More was spent than the final budget allowed.",
    "money moved": "One line is too high by about as much as another is too low.",
    "repeated page": "Two years show exactly the same amounts.",
    "another town's page": "The page holds the same amounts as the page of another town.",
}
COPIES = ("repeated page", "another town's page")
CODE = (Path("sampaguita/clues/leadNarrator.py"), Path("sampaguita/pdfReview/reportPassages.py"), Path("sampaguita/core/auditHarness.py"), Path("reference/auditPolicy.json"), LEADS)
BRIEF = """An exact check found something unusual in the statements of a town. Write for an auditor what to look at.
In "brief", say in one or two plain sentences which figure is unusual and what it is compared with. Write [F1], [F2] and so on wherever you mean a figure: its name, year, cell and amount are filled in there afterwards, so write no numbers of your own and do not repeat the name. Describe only what the findings say. Never say why it happened and never call it fraud or an error.
In "confidence", say how sure you are that the brief repeats the findings correctly."""
SEARCH = """The figure in question: {name}, in the statement "{statement}".
The numbered passages were written by the auditors of COA about this town. If one of them talks about this very figure or account, give its number. If none does, give "none". That is the usual case. In "confidence", say how sure you are of your answer, whichever it is."""
SAME_MATTER = """The figure in question: {name}, in the statement "{statement}".
A sentence of the auditors reads:
{quote}
Is this sentence about that same account or figure? A sentence about one part of a total is not about the total. In "reasoning", say in a few words which account the sentence is about."""


def briefs_path(lora=""):
    digest = hashlib.sha256(b"".join(path.read_bytes() for path in CODE) + lora.encode()).hexdigest()[:12]
    return FOLDER / f"briefs.{digest}.jsonl"


def saved_leads():
    return json.loads(LEADS.read_text(encoding="utf8")) if LEADS.exists() else []


def place_of(printed):
    return f"{printed['sheet'].strip()}!{printed['cell']}"


def money(amount):
    return shown(Decimal(str(amount)))


def figures_of_lead(lead):
    seen = {}
    for clue in lead["clues"][:MOST_CLUES]:
        for printed in clue["printed"][:MOST_PRINTED]:
            seen.setdefault((printed["report_year"], printed.get("file", ""), place_of(printed)), printed)
    return {f"F{position}": printed for position, printed in enumerate(seen.values(), 1)}


def figure_to_open(record, lead):
    printed = lead["clues"][0]["printed"]
    own = [item for item in printed if item["report_year"] == record["year"] and not other_town(item, record)]
    return (own or printed)[-1]


def caption_of(printed):
    return NUMBERING.sub("", printed["caption"].strip())


def other_town(printed, record):
    folder = Path(printed.get("file", "")).parent.name.replace("-", " ")
    return folder if folder and key_of(folder) != key_of(record["town"]) else ""


def details_of(printed, record):
    measure = "" if printed["measure"] == "amount" else f"{printed['measure']} "
    other = other_town(printed, record)
    return f"({measure}{printed['year']}, {place_of(printed)} in the report of {other}{' ' * bool(other)}{printed['report_year']}: {money(printed['amount'])})"


def filled(text, figures, record):
    told = set()

    def details(match):
        printed = figures[match[1]]
        if match[1] in told:
            return f"{place_of(printed)} of {printed['report_year']}"
        told.add(match[1])
        isNamed = text[: match.start()].rstrip().casefold().endswith(caption_of(printed).casefold())
        return ("" if isNamed else f"{caption_of(printed)} ") + details_of(printed, record)

    return REFERENCE.sub(details, text)


def when(printed, record):
    report = {0: "this report", -1: "the report of the year before", 1: "the next report"}.get(printed["report_year"] - record["year"], "another report")
    report = "the report of another town" if other_town(printed, record) else report
    column = {0: "this year", -1: "the year before", 1: "the next year"}.get(printed["year"] - record["year"], "another year")
    measure = {"actual": "actually spent or received, ", "final": "final budget, ", "original": "original budget, "}.get(printed["measure"], "")
    return f"{measure}for {column}, printed in {report}"


def comparison(first, second):
    return "equal to" if first == second else "higher than" if first > second else "lower than"


def findings_of(record, lead):
    figures = figures_of_lead(lead)
    places = {(printed["report_year"], printed.get("file", ""), place_of(printed)): mark for mark, printed in figures.items()}
    lines = []
    for clue in lead["clues"][:MOST_CLUES]:
        lines.append(f"Finding: {KINDS[clue['kind']]}")
        printed = clue["printed"][:MOST_PRINTED]
        marks = [places[item["report_year"], item.get("file", ""), place_of(item)] for item in printed]
        lines += [f'- [{mark}] is "{caption_of(item)}" {when(item, record)}' for mark, item in zip(marks, printed, strict=True)]
        if isinstance(clue.get("expected"), list):
            usual = zip(marks, printed, clue["expected"], strict=False)
            lines += [f"- [{mark}] is {comparison(item['amount'], amount)} what is usual" for mark, item, amount in usual]
        elif len(marks) == 2:
            lines.append(f"- [{marks[1]}] is {comparison(printed[1]['amount'], printed[0]['amount'])} [{marks[0]}]")
        if isinstance(clue.get("expected"), (int, float)):
            lines.append(f"- [{marks[-1]}] is {comparison(printed[-1]['amount'], clue['expected'])} what is usual")
        if clue["kind"] == "property not explained":
            lines.append("- purchases raise property and depreciation lowers it, so the two are not added together")
        if clue.get("regrouped"):
            lines.append("- the lines under this total were grouped in another way, so the change may only be a new grouping")
    return list(dict.fromkeys(lines))


def size_of(clue):
    if isinstance(clue.get("expected"), (int, float)):
        return f"It is {money(clue['gap'])} away from what is usual, which is {money(clue['low'])} to {money(clue['high'])}."
    return f"The {'repeated amount' if clue['kind'] in COPIES else 'difference'} is {money(clue['gap'])}."


def facts_of(record, lead):
    lines = [f"{record['town']}, {record['province']}, report of {record['year']}"]
    for clue in lead["clues"][:MOST_CLUES]:
        lines.append(f"{KINDS[clue['kind']]} {size_of(clue)}")
        lines += [f"- {caption_of(printed)} {details_of(printed, record)}" for printed in clue["printed"][:MOST_PRINTED]]
    return lines


def passages_for(tools, record, lead):
    key = (record["province"], record["town"])
    wanted, found = set(words_of(" ".join(printed["caption"] for clue in lead["clues"] for printed in clue["printed"]))), []
    gaps = {f"gap {position}": Decimal(str(clue["gap"])) for position, clue in enumerate(lead["clues"])}
    for year in (record["year"], record["year"] + 1):
        source = tools.sources.get((*key, year, SUMMARY))
        for passage in split_report(tools.pages(source), year) if source else ():
            passage = tagged(passage, table_figures()[record["town"], year], gaps)
            if TABLE not in passage.tags and len(passage.text) >= SHORTEST_PASSAGE:
                found.append((EXACT in passage.tags, len(wanted & set(words_of(passage.text))), passage))
    best = sorted(found, key=lambda item: (not item[0], -item[1]))[:MOST_PASSAGES]
    ordered = sorted((passage for *_, passage in best), key=lambda passage: (passage.year, passage.fromPage, int(passage.mark[1:])))
    return [replace(passage, mark=f"P{position}") for position, passage in enumerate(ordered, 1)]


class LeadNarrator:
    def __init__(self, server, tools, folder=None, offlineNoLlm=False):
        self.tools = tools
        self.harness = AuditHarness(server, folder=folder or FOLDER / "traces", offlineNoLlm=offlineNoLlm)

    def words_of_auditors(self, record, lead):
        known = {passage.mark: passage for passage in passages_for(self.tools, record, lead)}
        named = dict(name=caption_of(figure_to_open(record, lead)), statement=lead["statement"])
        if not known:
            return None, []
        form = answer_form(SHORT_REASON, passageId=dict(type="string", enum=[*known, NONE]))
        picked = self.harness.run(Task(SEARCH.format(**named), form, "\n".join(passage.line() for passage in known.values()), symbolic={}), 1)
        passage = known.get((picked.answer or {}).get("passageId"))
        if passage is None:
            return None, [picked.runId]
        again = self.harness.run(Task(SAME_MATTER.format(**named, quote=passage.text), answer_form(SHORT_REASON, same_matter=dict(type="boolean"))), 1)
        said = dict(quote=passage.text, report=passage.year, page=passage.fromPage, isPicture=PICTURE in passage.tags)
        return said if (again.answer or {}).get("same_matter") else None, [picked.runId, again.runId]

    def brief(self, record, lead):
        facts, figures = facts_of(record, lead), figures_of_lead(lead)

        def check(answer):
            named = REFERENCE.findall(answer["brief"])
            if unknown := sorted(set(named) - set(figures)):
                yield f"There is no figure {', '.join(unknown)}. Use only the numbers from the findings."
            if not named:
                yield "The brief names no figure. Write [F1], [F2] and so on where you mean a figure."
            if re.search(r"\d", REFERENCE.sub("", answer["brief"])):
                yield "Write no amounts, years or cells in the brief. They are filled in where you write [F1]."
            if not answer["brief"].rstrip().endswith((".", "!", "?")):
                yield "The brief breaks off. End it with a full sentence."

        form = answer_form(SHORT_REASON, brief=dict(type="string", maxLength=LONGEST_BRIEF))
        plain = dict(brief=f"{KINDS[lead['clues'][0]['kind']]} {' | '.join(f'[{mark}]' for mark in figures)}")
        opened = figure_to_open(record, lead)
        found = self.harness.run(Task(BRIEF, form, "\n".join(findings_of(record, lead)), check, symbolic=plain, quickRepairs=2), 1)
        answer = found.answer or {}
        auditors, runs = (None, []) if self.harness.offlineNoLlm else self.words_of_auditors(record, lead)
        return dict(
            id=f"{record['province']}|{record['town']}|{record['year']}|{lead['statement']}|{lead['name']}",
            level=lead["level"],
            brief=filled(answer["brief"], figures, record) if answer else "",
            cell=f"{place_of(opened)} in the report of {opened['report_year']}",
            size=size_of(lead["clues"][0]),
            facts=facts,
            auditors=auditors,
            provenanceMode=found.provenanceMode,
            runs=[found.runId, *runs],
        )


def leads_of(records, town="", year=None):
    return [(record, lead) for record in records for lead in record["places"] if (not town or record["town"] == town) and (year is None or record["year"] == year)]


def spoken(brief):
    lines = [f"{brief['level']}: {brief['brief'] or 'No brief passed the checks. The facts:'}"]
    lines += [] if brief["brief"] else brief["facts"][1:]
    lines.append(f"  {brief['size']} Open {brief['cell']}.")
    if said := brief["auditors"]:
        lines.append(f"  About this account COA wrote in the {said['report']} summary, page {said['page']}: \"{said['quote']}\"")
    lines.append(f"  {brief['provenanceMode']}")
    return "\n".join(lines)
