"""Per-workbook orchestration of Sampaguita 2.5P, shared by the development and the blind runs."""

from collections import defaultdict
from decimal import Decimal

from sampaguita.accounting.accountSolver import TIER1, TIER1_UNSCOPED, assign, classify, position_checks
from sampaguita.core.shared import display
from sampaguita.model.faceStatementOntology import CLASS, EXPANDED, HIGHLIGHTS, NONE
from sampaguita.structure.cellReread import reread

LEARNED = ("model", "head")


def accepted(answer):
    return bool(answer.get("cell") and answer.get("checked"))


def slot(workbook, line, year):
    return f"{workbook['id']}/{line}/{year}"


def baseline(workbook, sheets, raw, reportYear=2024):
    from sampaguita.readers import statementColumns

    groups = defaultdict(list)
    for sheet in sheets:
        sheet = dict(sheet, sha256=workbook["book_sha"], report_year=reportYear, kind="fs_workbook")
        role = statementColumns.role(sheet)
        if sheet["state"] != "visible":
            continue
        if role in ("position", "performance"):
            for (_, line, period), figure in statementColumns.figures(sheet, role):
                groups[slot(workbook, line, reportYear if period == "C" else reportYear - 1)].append(figure)
    for figure in [choice for choices in groups.values() for choice in choices if choice.get("cell")]:
        value = reread(raw[figure["sheet"]].get(figure["cell"]))
        figure["checked"] = value is not None and display(value) == Decimal(figure["value"])
        figure["source"] = str(value)
    return {
        slot(workbook, line, year): pick(groups[slot(workbook, line, year)])
        for line in HIGHLIGHTS
        for year in (reportYear, reportYear - 1)
    }


def pick(choices):
    best = [choice for choice in choices if choice["cell"]] or choices
    return best[0] if len(best) == 1 else dict(status="multiple sheets" if best else "no statement")


def missing(workbook, reportYear=2024):
    return {
        slot(workbook, line, year): dict(status="no statement")
        for line in HIGHLIGHTS
        for year in (reportYear, reportYear - 1)
    }


def annotate(blocks, decisions, source="model"):
    for block in blocks:
        for row in block["rows"]:
            if row["id"] in decisions:
                row[source] = decisions[row["id"]]


def vote(source):
    def learned(row):
        learnedAnswer = row.get(source) or {}
        cls = learnedAnswer.get("cls")
        return cls if cls and cls != NONE and not learnedAnswer.get("ood") else None

    return learned


def extract(workbook, blocks, base, raw, tiers, classes, eligible=(), reportYear=2024):
    learned = {source: vote(source) for source in LEARNED if source in tiers}

    def source(sheet, cell):
        return reread(raw.get(sheet, {}).get(cell))

    for block in blocks:
        for row in block["rows"]:
            row["account"] = classify(block, row, None, learned, tiers)
    out = {}
    for year in (reportYear, reportYear - 1):
        fixed = {
            CLASS[line]: base[slotKey] for line in HIGHLIGHTS if accepted(base.get(slotKey := slot(workbook, line, year), {}))
        }
        for cls, record in assign(blocks, year, fixed, classes, source, True).items():
            if (
                record.get("cell")
                and record["tier"] in LEARNED
                and record["evidence"] not in (TIER1, TIER1_UNSCOPED)
                and cls not in eligible
            ):
                record = dict(
                    reason="unverified",
                    cell="",
                    tier=record["tier"],
                    proposals=[
                        dict(
                            row=record["row"],
                            caption=record["caption"],
                            tier=record["tier"],
                            rejected="class outside the risk-controlled set",
                            p=record.get("p"),
                        )
                    ],
                )
            out[cls, year] = record
    return out


def merge(workbook, base, decided, reportYear=2024):
    out = {}
    for year in (reportYear, reportYear - 1):
        firstPassAnswers = {line: base[slot(workbook, line, year)] for line in HIGHLIGHTS}
        values = {CLASS[line]: Decimal(answer["value"]) for line, answer in firstPassAnswers.items() if accepted(answer)}
        sheets = {answer["sheet"] for line, answer in firstPassAnswers.items() if accepted(answer) and line in HIGHLIGHTS[:3]}
        flags = []
        if len(sheets) == 1:
            flags = [checkName for checkName, ok, _ in position_checks(values, []) if not ok]
        for line in HIGHLIGHTS:
            slotKey = slot(workbook, line, year)
            firstPassAnswer, decision = firstPassAnswers[line], decided.get((CLASS[line], year), {})
            failed = [check["name"] + " fails" for check in decision.get("checks", []) if not check["holds"]]
            if accepted(firstPassAnswer):
                record = dict(firstPassAnswer, flags=list(flags) if line in HIGHLIGHTS[:3] else [])
                if decision.get("tier") == "first_pass":
                    record["flags"] += failed
                if decision.get("cell") and decision.get("tier") != "first_pass" and decision["value"] != str(firstPassAnswer["value"]):
                    record["flags"].append("sheets_disagree")
                record["evidence"] = dict(
                    tier="first_pass",
                    checks=decision.get("checks", []) if decision.get("tier") == "first_pass" else [],
                    level=decision.get("evidence", "") if decision.get("tier") == "first_pass" else "",
                )
            elif decision.get("cell") and decision.get("checked"):
                record = dict(
                    status=decision["status"],
                    sheet=decision["sheet"],
                    cell=decision["cell"],
                    value=decision["value"],
                    raw=decision["raw"],
                    formula=decision["formula"],
                    labels=decision["caption"],
                    axis=decision["axis"],
                    checked=True,
                    source=decision["source"],
                    flags=failed,
                    evidence=dict(
                        tier=decision["tier"],
                        level=decision["evidence"],
                        block=decision["block"],
                        row=decision["row"],
                        children=decision["children"],
                        checks=decision["checks"],
                        promoted_from=decision.get("promoted_from", ""),
                    ),
                )
            else:
                record = dict(firstPassAnswer, reason=decision.get("reason") or firstPassAnswer.get("status", ""))
            out[slotKey] = record
    return out


def expanded(workbook, decided, reportYear=2024):
    out = {}
    for cls in EXPANDED:
        for year in (reportYear, reportYear - 1):
            decision = decided.get((cls, year), {})
            slotKey = f"{workbook['id']}/{cls}/{year}"
            if decision.get("cell") and decision.get("checked"):
                out[slotKey] = dict(
                    status=decision["status"],
                    sheet=decision["sheet"],
                    cell=decision["cell"],
                    value=decision["value"],
                    labels=decision["caption"],
                    tier=decision["tier"],
                    evidence=decision["evidence"],
                    checks=decision["checks"],
                    checked=True,
                    row=decision["row"],
                    p=decision.get("p"),
                )
            else:
                out[slotKey] = dict(
                    status="abstained",
                    reason=decision.get("reason", "no_candidate"),
                    cell="",
                    proposals=decision.get("proposals", []),
                )
                if decision.get("failed_equations"):
                    out[slotKey]["failed_equations"] = decision["failed_equations"]
    return out
