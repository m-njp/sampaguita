import json
import re
from collections import Counter
from pathlib import Path

from sampaguita.core.auditHarness import (
    ABSTAINED,
    AuditHarness,
    Task,
    Trace,
    assistant_message,
    is_sure,
    parsed,
)
from sampaguita.core.policy import load_policy, role_definitions_text
from sampaguita.core.shared import RESULTS
from sampaguita.model.auditTools import ToolProblem, checked_arguments, definitions
from sampaguita.model.classNames import LABELS, NONE

CHECKS = Path("reference/localModelChecks.json")
NONSENSE = Path("artifacts/model/challenges/ood.jsonl")
BASELINE = RESULTS / "localModel" / "antiLobotomy.json"
PILLARS = ("vision", "reasoning", "tools", "wording", "restraint")
REPEATED_WORDS = 12
MOST_REPEATS = 4
MOST_STEPS = 3
WORDING_BOOKS = 4
MOST_WORDING = 16
MOST_NONSENSE = 20
OWN_WORDS = (
    "First say what the words of the row itself mean. If they do not name money of any kind, the answer is none, wherever the row stands. "
    "The section, the level and the lines around it only help to choose between accounts that the words already fit."
)
ROW = re.compile(r"(?m)^Row: (.*)$")
TEXT = dict(type="string")


def schema_of(**fields):
    fields = dict(reasoning=dict(type="string", maxLength=600)) | fields
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


LINE_ANSWER = schema_of(account=dict(type="string", enum=list(LABELS)), confidence=dict(type="number", minimum=0, maximum=1))
FINDING_ANSWER = schema_of(settled=dict(type="boolean"), cell=TEXT, printed=TEXT, computed=TEXT, difference=TEXT, explanation=TEXT)


def read_checks():
    return json.loads(CHECKS.read_text(encoding="utf8"))


def repeats(text):
    words = text.split()
    runs = Counter(tuple(words[start : start + REPEATED_WORDS]) for start in range(len(words) - REPEATED_WORDS + 1))
    return max(runs.values(), default=0) >= MOST_REPEATS


def image_message(question, image):
    return dict(role="user", content=[dict(type="text", text=question), dict(type="image_url", image_url=dict(url=image))])


def see_page(server, tools, case):
    image = tools.inspect_pdf_page_vision(case["town"], case["year"], case["page"]).image
    counts = {name: dict(type="integer") for name in case["expect"]}
    reply = server.grammar_completion([image_message(case["question"], image)], schema_of(**counts))
    answer = parsed(reply) or {}
    right = sum(answer.get(name) == expected for name, expected in case["expect"].items())
    return dict(right=right, wrong=len(case["expect"]) - right, answer=answer)


def reasoning_of(path):
    events = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    return [event["reply"] for event in events if event["event"] in ("gear 2", "conclusion")]


def same_answer(answer, expected):
    def plain(value):
        return value.strip().rpartition("!")[2].lstrip("-₱P ").strip("()") if isinstance(value, str) else value

    return bool(answer) and all(plain(answer.get(name)) == plain(value) for name, value in expected.items())


def investigate(harness, cases):
    out = dict(right=0, wrong=0, abstained=0, loops=0, starved=0, cases=[])
    for case in cases:
        outcome = harness.run(Task(case["question"], FINDING_ANSWER), gear=2)
        steps = reasoning_of(Path(harness.folder) / f"{outcome.runId}.jsonl")
        out["loops"] += any(repeats(step["reasoning"]) for step in steps)
        out["starved"] += any(not step["reasoning"].strip() or step["finish"] == "length" for step in steps)
        kind = "abstained" if outcome.provenanceMode == ABSTAINED else "right" if same_answer(outcome.answer, case["expect"]) else "wrong"
        out[kind] += 1
        out["cases"].append(dict(question=case["question"], outcome=kind, provenanceMode=outcome.provenanceMode, answer=outcome.answer, runId=outcome.runId, steps=len(steps)))
    return out


def call_problem(tools, call, case):
    name = call["function"]["name"]
    parameters = {item["function"]["name"]: item["function"]["parameters"] for item in definitions()}
    try:
        if name not in parameters:
            return f"there is no tool {name}"
        given = checked_arguments(parameters[name], call["function"]["arguments"])
        tools.call(name, given)
    except ToolProblem as refused:
        return f"{name}: {refused}"
    fits = name != case["tool"] or all(given.get(field) == value for field, value in case["arguments"].items())
    return "" if fits else f"{name}: {given}"


def reach_tools(harness, cases):
    out = dict(right=0, wrong=0, misses=[])
    for case in cases:
        trace, asked = Trace(harness.folder), {}
        messages, called, problems = harness.opening(Task(case["question"], FINDING_ANSWER)), [], []
        for _ in range(MOST_STEPS):
            step = harness.server.thinking_tool_step(messages, definitions())
            trace.add("gear 2", reply=step)
            called += [call["function"]["name"] for call in step["toolCalls"]]
            problems += [problem for call in step["toolCalls"] if (problem := call_problem(harness.tools, call, case))]
            if case["tool"] in called or not step["toolCalls"]:
                break
            messages.append(assistant_message(step))
            for call, (text, _) in zip(step["toolCalls"], harness.use_tools(step["toolCalls"], asked, trace), strict=True):
                messages.append(dict(role="tool", tool_call_id=call["id"], content=text))
        isRight = case["tool"] in called and not problems
        out["right" if isRight else "wrong"] += 1
        out["misses"] += [] if isRight else [dict(tool=case["tool"], called=called, problems=problems)]
    return out


def line_question(row):
    return f"{role_definitions_text(load_policy(), row['role'])}\n{row['prompt']}\n{OWN_WORDS}"


def company_rows():
    from sampaguita.model.rowPrompts import prompt
    from sampaguita.model.trainingRows import rows_of
    from sampaguita.structure.workbookPanels import PANEL, load, read_book, structure
    from verification.checks.layoutStress import company_words

    found = {}
    for member in [item for item in load(PANEL / "inventory.json") if "book" in item][:WORDING_BOOKS]:
        sheets, _ = read_book(PANEL / member["book"])
        blocks, _ = structure(member, sheets)
        places = {row["id"]: (block, row) for block in blocks for row in block["rows"]}
        for row in rows_of(member, blocks, member.get("report_year", 2024)):
            caption = company_words(row["caption"] or "", 0)
            if row["label"] not in (None, NONE) and caption != row["caption"]:
                question = company_words(prompt(*places[row["id"]]), 0)
                found.setdefault((row["role"], caption.casefold()), dict(role=row["role"], caption=caption, label=row["label"], prompt=question))
    return list(found.values())[:MOST_WORDING]


def nonsense_rows():
    found = {}
    with NONSENSE.open(encoding="utf8") as stream:
        for line in stream:
            row = json.loads(line)
            found.setdefault(ROW.search(row["prompt"])[1], dict(role=row["role"], caption=ROW.search(row["prompt"])[1], label=NONE, prompt=row["prompt"]))
    return list(found.values())[:MOST_NONSENSE]


def name_lines(server, rows):
    out = dict(right=0, wrong=0, unsure=0, misses=[])
    for row in rows:
        reply = server.grammar_completion([dict(role="user", content=line_question(row))], LINE_ANSWER)
        answer = parsed(reply) or dict(account=None, confidence=0)
        kind = "right" if answer["account"] == row["label"] else "wrong" if is_sure(answer, load_policy()) and answer["account"] != NONE else "unsure"
        out[kind] += 1
        if kind != "right":
            out["misses"].append(dict(caption=row["caption"], expected=row["label"], answer=answer["account"], confidence=answer["confidence"]))
    return out


def measure(textServer, tools, folder, checks=None):
    checks = checks or read_checks()
    harness = AuditHarness(textServer, tools, definitions(), folder=folder)
    return dict(
        vision=see_page(textServer, tools, checks["vision"]),
        reasoning=investigate(harness, checks["investigations"]),
        tools=reach_tools(harness, checks["tools"]),
        wording=name_lines(textServer, company_rows()),
        restraint=name_lines(textServer, nonsense_rows()),
    )


def verdicts(measured, baseline=None):
    reasoning = measured["reasoning"]
    passed = dict(
        vision=measured["vision"]["wrong"] == 0,
        reasoning=not (reasoning["wrong"] or reasoning["loops"] or reasoning["starved"] or reasoning["abstained"]),
        tools=measured["tools"]["wrong"] == 0,
        wording=measured["wording"]["wrong"] == 0,
        restraint=measured["restraint"]["wrong"] == 0,
    )
    for name in PILLARS if baseline else ():
        passed[name] = passed[name] and measured[name]["right"] >= baseline[name]["right"]
    return passed
