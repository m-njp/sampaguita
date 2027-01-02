import argparse
import json
import sys

AT_ONCE = 2
STOP_WORDS = ("", "exit", "quit", "stop")
LEADS_ONLY = "These answers are leads for an auditor, not findings: read the page before using one."


def print_every_letter():
    if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")


def adapter_option(parser):
    print_every_letter()
    parser.add_argument("--lora", default="", metavar="NAME", help="use a trained adapter named in source.json")


def text_server(lora):
    from sampaguita.model.localLlm import LocalServer

    return LocalServer(lora=lora or None, questionsAtOnce=AT_ONCE, mmprojOffload=False)


def restatement_audit(arguments):
    from sampaguita.model.localLlm import LocalServer, ModelRefused, ModelUnavailable
    from sampaguita.pdfReview import restatementAudit

    parser = argparse.ArgumentParser(
        prog="run.py restatement-audit", description="Read the Executive Summaries beside every figure that was printed differently a year later, and say whether they give a reason. " + LEADS_ONLY
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--benchmark", action="store_true", help="compare with the 15 passages a person reviewed")
    mode.add_argument("--all", action="store_true", help="read all 66 pairs of reports, about half an hour; a stopped run goes on where it ended")
    mode.add_argument("--summary", action="store_true", help="only count what --all has saved")
    parser.add_argument("--vision", action="store_true", help="first read pages that are only a picture")
    adapter_option(parser)
    options = parser.parse_args(arguments)
    evidence = restatementAudit.Evidence()
    if options.summary:
        show_restatements(restatementAudit, options.lora)
        return
    try:
        if options.vision:
            reports = restatementAudit.reviewed_reports() if options.benchmark else restatementAudit.bundle_reports()
            with LocalServer("visionMode", lora=options.lora or None) as server:
                for progress in evidence.read_pictures(server, reports):
                    print(progress, flush=True)
        with text_server(options.lora) as server:
            if options.benchmark:
                record = restatementAudit.benchmark(server, evidence, options.lora)
                for case in record["cases"]:
                    print(f"{case['town']} {case['publication']}, {case['scope']}: {case['decision']} (reviewed as {case['expected']})")
                print(json.dumps(record["score"], indent=1))
                return
            for record in restatementAudit.audit_all(server, evidence, options.lora):
                told = ", ".join(f"{line['line']} {line['status']}" for line in record["lines"])
                print(f"{record['id']}: {told}", flush=True)
    except (ModelUnavailable, ModelRefused) as problem:
        raise SystemExit(str(problem)) from None
    show_restatements(restatementAudit, options.lora)


def show_restatements(restatementAudit, lora):
    print(json.dumps(restatementAudit.summary_of(restatementAudit.read_lines(restatementAudit.all_path(lora))), indent=1))
    print(LEADS_ONLY)


def lead_briefs(arguments):
    from sampaguita.clues import leadNarrator
    from sampaguita.model.auditTools import AuditTools, ToolProblem
    from sampaguita.model.localLlm import ModelRefused, ModelUnavailable
    from sampaguita.pdfReview.restatementAudit import side_by_side

    parser = argparse.ArgumentParser(prog="run.py lead-briefs", description="Write a short brief for what Where to Look found, with the cell to open and what COA wrote about it.")
    parser.add_argument("town", help="the town")
    parser.add_argument("--year", type=int, help="only this report")
    parser.add_argument("--province", default="", help="only needed when two towns share a name")
    parser.add_argument("--most", type=int, default=5, help="how many findings, the most unusual first")
    parser.add_argument("--offline-no-llm", action="store_true", help="only list the facts, without the local model")
    adapter_option(parser)
    options = parser.parse_args(arguments)
    tools = AuditTools()
    try:
        province, town = tools.place(options.town, options.province)
    except ToolProblem as problem:
        raise SystemExit(str(problem)) from None
    records = [record for record in leadNarrator.saved_leads() if record["province"] == province]
    found = sorted(leadNarrator.leads_of(records, town, options.year), key=lambda item: (item[1]["level"] != "Very Unusual", -item[1]["size"]))[: options.most]
    if not found:
        print("Where to Look has nothing unusual for that report.")
        return
    if options.offline_no_llm:
        narrator = leadNarrator.LeadNarrator(None, tools, offlineNoLlm=True)
        print("\n\n".join(leadNarrator.spoken(narrator.brief(record, lead)) for record, lead in found))
        return
    try:
        with text_server(options.lora) as server:
            narrator = leadNarrator.LeadNarrator(server, tools)
            path = leadNarrator.briefs_path(options.lora)
            items = [(f"{record['province']}|{record['town']}|{record['year']}|{lead['statement']}|{lead['name']}", record, lead) for record, lead in found]
            for _ in side_by_side(server, path, narrator.brief, items):
                pass
    except (ModelUnavailable, ModelRefused) as problem:
        raise SystemExit(str(problem)) from None
    from sampaguita.pdfReview.restatementAudit import read_lines

    saved = {brief["id"]: brief for brief in read_lines(path)}
    print("\n\n".join(f"{record['town']} {record['year']}, {leadNarrator.spoken(saved[name])}" for name, record, _ in items))


def audit_chat(arguments):
    from sampaguita.model import auditChat
    from sampaguita.model.auditTools import ToolProblem
    from sampaguita.model.localLlm import LocalServer, ModelRefused, ModelUnavailable

    parser = argparse.ArgumentParser(prog="run.py audit-chat", description="Ask the local model about a town's reports. It finds the workbook and the summary by itself, and nothing leaves this computer.")
    parser.add_argument("target", metavar="FILE_OR_TOWN", help="a town, or a workbook or PDF of it")
    parser.add_argument("--year", type=int, help="the report; without it, the latest one")
    parser.add_argument("--town", default="", help="the town of a workbook whose titles do not name it")
    parser.add_argument("--province", default="", help="only needed when two towns share a name")
    parser.add_argument("--question", action="append", help="ask this and stop; can be given more than once")
    adapter_option(parser)
    options = parser.parse_args(arguments)
    try:
        tools, home = auditChat.resolve_target(options.target, options.year, options.town, options.province)
        print(f"{home[1]}, {home[0]}, report of {home[2]}", flush=True)
        with LocalServer(lora=options.lora or None) as server:
            chat = auditChat.AuditChat(server, tools, home)
            for question in options.question or typed_questions():
                print(f"\n{question}" if options.question else "", flush=True)
                print(auditChat.spoken(chat.ask(question)), flush=True)
    except (ToolProblem, ModelUnavailable, ModelRefused) as problem:
        raise SystemExit(str(problem)) from None


def typed_questions():
    print("Ask a question. An empty line ends the talk.")
    while True:
        print("> ", end="", flush=True)
        question = sys.stdin.readline().strip()
        if question.casefold() in STOP_WORDS:
            return
        yield question
