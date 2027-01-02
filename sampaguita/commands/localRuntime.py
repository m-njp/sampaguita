import argparse
import json
import time

LAYOUTS = (
    ("all layers on the card", {}),
    ("without flash attention", dict(flashAttn=False)),
    ("smaller memory type", dict(cacheTypeK="q8_0", cacheTypeV="q8_0")),
    ("picture reader on the card", dict(mmprojOffload=True, noMmprojOffloadFallback=False)),
    ("28 layers on the card", dict(nGpuLayers=28)),
    ("20 layers on the card", dict(nGpuLayers=20)),
)
SPEED_TOKENS = 128
SPEED_LINES = 260


def card_memory():
    from sampaguita.commands.cardReadings import graphics_card

    return (graphics_card() or {}).get("used")


def speed(server):
    lines = "\n".join(f"Row {position}: Cash in Bank, Local Currency, Current Account, {position * 1_037:,}.50" for position in range(SPEED_LINES))
    started = time.monotonic()
    reply = server.chat(
        [dict(role="user", content=f"{lines}\nDescribe these rows in one long paragraph.")],
        chat_template_kwargs=dict(enable_thinking=False),
        max_tokens=SPEED_TOKENS,
    )
    timings = reply["timings"]
    return dict(
        prompt_tokens=reply["usage"].get("prompt_tokens"),
        prompt_per_second=round(timings.get("prompt_per_second", 0)),
        answer_per_second=round(timings.get("predicted_per_second", 0), 1),
        seconds=round(time.monotonic() - started, 1),
    )


def compare_layouts():
    from sampaguita.model.localLlm import LocalServer, ModelRefused, ModelUnavailable

    out, before = [], card_memory()
    for name, changes in LAYOUTS:
        started = time.monotonic()
        try:
            with LocalServer(**changes) as server:
                ready = round(time.monotonic() - started, 1)
                measured = speed(server)
                out.append(dict(layout=name, started_in=ready, **measured, card_memory_mb=card_memory() - before if before else None))
        except (ModelUnavailable, ModelRefused) as problem:
            out.append(dict(layout=name, problem=str(problem).splitlines()[0]))
        print(json.dumps(out[-1]), flush=True)
    return out


def smoke(lora):
    from sampaguita.core.auditHarness import TRACES, AuditHarness, Task
    from sampaguita.model import modelHealth
    from sampaguita.model.auditTools import AuditTools, definitions
    from sampaguita.model.localLlm import LocalServer

    checks, tools = modelHealth.read_checks(), AuditTools()
    with LocalServer(lora=lora) as server:
        quick = server.grammar_completion([dict(role="user", content="Is cash an asset?")], modelHealth.schema_of(answer=dict(type="boolean")))
        case = checks["investigations"][0]
        outcome = AuditHarness(server, tools, definitions(), folder=TRACES).run(Task(case["question"], modelHealth.FINDING_ANSWER), gear=2)
        text = dict(gear_1=json.loads(quick["content"])["answer"] is True, gear_2=modelHealth.same_answer(outcome.answer, case["expect"]), provenanceMode=outcome.provenanceMode)
    with LocalServer("visionMode", lora=lora) as server:
        seen = modelHealth.see_page(server, tools, checks["vision"])
    return text | dict(vision=seen["wrong"] == 0)


def five_pillars(lora):
    from sampaguita.core.auditHarness import TRACES
    from sampaguita.model import modelHealth
    from sampaguita.model.auditTools import AuditTools
    from sampaguita.model.localLlm import LocalServer, ModelUnavailable, read_source

    baseline = None
    if lora:
        if not modelHealth.BASELINE.exists():
            raise ModelUnavailable("Measure the base model first: run.py llm-check --anti-lobotomy")
        baseline = json.loads(modelHealth.BASELINE.read_text(encoding="utf8"))["measured"]
    with LocalServer(lora=lora) as server:
        measured = modelHealth.measure(server, AuditTools(), TRACES)
    record = dict(model=read_source()["files"], adapter=lora, measured=measured, passed=modelHealth.verdicts(measured, baseline))
    target = modelHealth.BASELINE.with_name(f"antiLobotomy-{lora}.json") if lora else modelHealth.BASELINE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return record


def llm_check(arguments):
    from sampaguita.model.localLlm import ModelRefused, ModelUnavailable, file_problems, read_source

    parser = argparse.ArgumentParser(prog="run.py llm-check", description="Check the files of the local model, start it on this computer and ask it questions with known answers.")
    parser.add_argument("--bench-layers", action="store_true", help="compare speed and graphics memory of several settings")
    parser.add_argument("--lora", nargs="?", const="", metavar="NAME", help="use a trained adapter from source.json; without a name, the only one there")
    parser.add_argument("--anti-lobotomy", action="store_true", help="measure the five abilities a trained adapter must not lose, about five minutes")
    options = parser.parse_args(arguments)
    try:
        source = read_source()
        if problems := list(file_problems(source)):
            raise ModelUnavailable("\n".join(problems))
        print("Every file matches its recorded hash.", flush=True)
        lora = options.lora
        if lora == "":
            names = list(source["optionalAdapters"])
            if len(names) != 1:
                raise ModelUnavailable(f"Name the adapter. Listed in source.json: {', '.join(names) or 'none'}.")
            lora = names[0]
        if options.bench_layers:
            compare_layouts()
            return
        result = five_pillars(lora) if options.anti_lobotomy else smoke(lora)
    except (ModelUnavailable, ModelRefused) as problem:
        raise SystemExit(str(problem)) from None
    print(json.dumps(result, indent=1))
    passed = result["passed"] if options.anti_lobotomy else {name: result[name] for name in ("gear_1", "gear_2", "vision")}
    if failed := [name for name, held in passed.items() if not held]:
        raise SystemExit(f"Not passed: {', '.join(failed)}")
