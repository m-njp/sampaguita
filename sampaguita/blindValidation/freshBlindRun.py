"""Fresh blind validation of Sampaguita 2.5P: ingest, lock, frozen runs, seals and scores."""

import argparse
import json
from pathlib import Path

from sampaguita.blindValidation.blindFiles import (
    NO_BOOK,
    PAIR,
    YEAR,
    blind,
    check_seal,
    members,
    saved,
    seal,
    slots,
    use_extra,
    work,
    write,
)
from sampaguita.blindValidation.blindIngest import ingest, known_sources
from sampaguita.blindValidation.blindScoring import reread_gold, score
from sampaguita.blindValidation.expandedGoldAudit import YEARS, canonical, put
from sampaguita.blindValidation.highlightScoring import printed_amount
from sampaguita.core.shared import sha
from sampaguita.model.faceStatementOntology import CLASS, EXPANDED, HIGHLIGHTS
from sampaguita.structure.cellReread import XLRD

INSTRUCTIONS = Path("private-records/blind-audit-instructions.md")
MODES = ("ingest", "first-pass", "graph", "audit-package", "audit-import", "score", "discover")


def printed_slot(pair, year):
    value = printed_amount(pair, year == YEAR)
    if value is None:
        return dict(status="no workbook", value=None, flags=["No workbook"])
    return dict(status="pdf", value=value, page=pair["page"], flags=["No workbook"])


def run_first_pass():
    from sampaguita.accounting.workbookPipeline import baseline, missing
    from sampaguita.readers.pageText import pages_of
    from sampaguita.readers.tableLayout import read_pairs
    from sampaguita.structure.cellReread import read_book

    check_seal("lock")
    base, docs = {}, []
    for member in saved("inventory"):
        base |= baseline(member, *read_book(blind() / member["book"]), YEAR) if member.get("book") else missing(member, YEAR)
        if member.get("summary"):
            file = str((blind() / member["summary"]).resolve())
            docs.append(dict(town=member["id"], fiscal_year=YEAR, file=file, sha256=member["summary_sha"]))
    pages = (page for document in docs for page in pages_of(document))
    pdf = [pair | dict(file=f"sources/{pair['town']}.pdf") for pair in read_pairs(pages)]
    pairs = {(pair["town"], pair["line"]): pair for pair in pdf}
    nobook = {
        f"{member['id']}/{line}/{year}": printed_slot(pairs.get((member["id"], line)), year)
        for member in members(NO_BOOK)
        for line in HIGHLIGHTS
        for year in YEARS
    }
    outputs = dict(deterministic=base, pdf=pdf, nobook=nobook)
    for name, answers in outputs.items():
        write(name, answers)
    seal("first", [blind() / f"{name}.json" for name in outputs])


def saved_readings():
    path = work() / "readings.jsonl"
    return {record["id"]: record for record in map(json.loads, path.read_text(encoding="utf8").splitlines())} if path.exists() else {}


def read_member(server, member):
    from sampaguita.accounting import equationTerms, graphBinder, workbookPipeline
    from sampaguita.model.auditTools import Source
    from sampaguita.structure.cellReread import read_book, reread
    from sampaguita.structure.workbookPanels import structure

    sheets, raw = read_book(blind() / member["book"])
    blocks, _ = structure(member, sheets, YEAR)
    source = Source(member["province"], member["town"], YEAR, "fs_workbook", blind() / member["book"], member["book_sha"])
    harness = graphBinder.sheet_harness(server, source, sheets, {}, work() / "traces")
    decided, bindings = equationTerms.read_book(blocks, sheets, harness, lambda sheet, cell: reread(raw.get(sheet, {}).get(cell)), YEARS)
    return dict(
        id=member["id"],
        book_sha=member["book_sha"],
        highlights=workbookPipeline.merge(member, workbookPipeline.missing(member, YEAR), decided, YEAR),
        expanded=workbookPipeline.expanded(member, decided, YEAR),
        named=[[binding.graph.sheet, row, account] for binding in bindings for account, row in binding.rows.items()],
        modes=[binding.provenanceMode for binding in bindings],
    )


def read_members(server, inventory):
    readings = saved_readings()
    work().mkdir(parents=True, exist_ok=True)
    for member in inventory:
        if not member.get("book") or member["id"] in readings:
            continue
        readings[member["id"]] = json.loads(json.dumps(read_member(server, member), default=str))
        with (work() / "readings.jsonl").open("a", encoding="utf8", newline="\n") as stream:
            stream.write(json.dumps(readings[member["id"]], ensure_ascii=False, sort_keys=True) + "\n")
        print(f"{len(readings)} workbooks read", flush=True)
    return readings


def read_by_rules(member, base):
    from sampaguita.accounting import workbookPipeline
    from sampaguita.structure.cellReread import read_book
    from sampaguita.structure.workbookPanels import structure

    sheets, raw = read_book(blind() / member["book"])
    blocks, _ = structure(member, sheets, YEAR)
    decided = workbookPipeline.extract(member, blocks, base, raw, tuple(CLASS.values()), YEAR)
    wide = workbookPipeline.extract(member, blocks, base, raw, EXPANDED, YEAR)
    return workbookPipeline.merge(member, base, decided, YEAR), workbookPipeline.expanded(member, wide, YEAR)


def first_pass_expanded(member, base):
    from sampaguita.accounting.workbookPipeline import accepted

    lineOf, out = {cls: line for line, cls in CLASS.items()}, {}
    for cls in EXPANDED:
        for year in YEARS:
            answer = base.get(f"{member['id']}/{lineOf.get(cls)}/{year}", dict(status="not read by the first pass"))
            isTaken = accepted(answer)
            out[f"{member['id']}/{cls}/{year}"] = answer if isTaken else dict(status="abstained", reason=answer.get("status", ""), cell="")
    return out


def run_sampaguita(server):
    check_seal("lock")
    check_seal("first")
    inventory, base = saved("inventory"), saved("deterministic")
    readings = read_members(server, inventory)
    out = dict(graph={}, graph_expanded={}, rules={}, rules_expanded={}, first_pass_expanded={})
    for member in inventory:
        if not member.get("book"):
            own = {slot: answer for slot, answer in base.items() if slot.startswith(member["id"] + "/")}
            out["graph"] |= own
            out["rules"] |= own
            continue
        reading = readings[member["id"]]
        if reading["book_sha"] != member["book_sha"]:
            raise ValueError(f"The saved reading belongs to another workbook: {member['id']}")
        rules, rulesExpanded = read_by_rules(member, base)
        out["graph"] |= reading["highlights"]
        out["graph_expanded"] |= reading["expanded"]
        out["rules"] |= rules
        out["rules_expanded"] |= rulesExpanded
        out["first_pass_expanded"] |= first_pass_expanded(member, base)
    for name, answers in out.items():
        write(name, answers)
    seal("second", [*(blind() / f"{name}.json" for name in out), work() / "readings.jsonl"])
    return out


def audit_package(dest):
    check_seal("second")
    dest = Path(dest)
    towns = []
    for member in members(PAIR, NO_BOOK):
        files = {name: Path(member[name]).name for name in ("book", "summary") if name in member}
        for name, file in files.items():
            put(dest / "sources" / file, (blind() / member[name]).read_bytes())
            assert sha(dest / "sources" / file) == member[name + "_sha"]
        about = dict(id=member["id"], province=member["province"], municipality=member["town"], stratum=member["stratum"])
        towns.append(about | dict(workbook=files.get("book"), summary=files.get("summary")))
    put(dest / "slots.json", canonical(dict(municipalities=towns, slots=slots())))
    put(dest / "AUDIT.md", INSTRUCTIONS.read_text(encoding="utf8").encode())
    put(dest / "tools" / XLRD.name, XLRD.read_bytes())
    return dest


def discover():
    from sampaguita.discovery.unknownCaptions import cluster, unknown_rows
    from sampaguita.structure.cellReread import read_book
    from sampaguita.structure.workbookPanels import group, structure

    if not (blind() / "metrics.json").exists():
        raise SystemExit("Discovery on the fresh panel is a post-scoring report: score first")
    readings, rows = saved_readings(), []
    for member in saved("inventory"):
        if member.get("book"):
            sheets, _ = read_book(blind() / member["book"])
            blocks, _ = structure(member, sheets, YEAR)
            named = {(sheet, row) for sheet, row, _ in readings[member["id"]]["named"]}
            rows += unknown_rows(blocks, named, member["id"], group(member))
    report = cluster(rows) | dict(scope="fresh blind panel, after scoring (report only)")
    write("unknown_captions", report)
    return report


def run_step(args):
    if args.mode == "ingest":
        _, checks = ingest(args.inputs, known_sources(), args.metadata)
        print(json.dumps(checks, indent=1))
    elif args.mode == "first-pass":
        run_first_pass()
        print("first seal written")
    elif args.mode == "graph":
        from sampaguita.model.localLlm import LocalServer

        with LocalServer() as server:
            out = run_sampaguita(server)
        print("second seal written", {name: len(answers) for name, answers in out.items()})
    elif args.mode == "audit-package":
        print("audit package", audit_package(args.dest))
    elif args.mode == "audit-import":
        audit, counts = reread_gold(args.gold)
        print("third seal written", len(audit["reviewed"]), dict(counts))
    elif args.mode == "score":
        metrics = score()
        print(json.dumps({name: metrics[name] for name in ("gates", "gain", "intervals")}, indent=1))
    else:
        found = discover()
        print(found["captions"], "captions", found["rows"], "rows", len(found["clusters"]), "clusters")


def main(argv=None):
    from sampaguita.blindValidation.preBlindFreeze import verify

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--inputs", type=Path, help="the quarantine folder written by the download agent")
    parser.add_argument("--metadata", type=Path, help="rename-only adapted metadata (protocol section 2)")
    parser.add_argument("--dest", type=Path, help="the audit package folder")
    parser.add_argument("--gold", type=Path, help="the auditor's gold.json")
    parser.add_argument("--extra", action="store_true", help="the secondary extra panel (protocol section 8)")
    args = parser.parse_args(argv)
    if args.extra:
        use_extra()
    verify(full=args.mode == "ingest")
    run_step(args)
