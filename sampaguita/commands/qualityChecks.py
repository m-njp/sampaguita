import json


def broken_totals(arguments):
    from sampaguita.accounting.brokenTotals import review

    result = review()
    print(json.dumps({name: len(value) if isinstance(value, list) else value for name, value in result.items()}, indent=1))


def graph_benchmark(arguments):
    import argparse

    from sampaguita.model.localLlm import LocalServer, ModelUnavailable
    from verification.checks import graphBenchmark, regionTwoScore

    parser = argparse.ArgumentParser(prog="run.py graph-benchmark", description="Test how the local model names whole sheets: the answer keys of Region I, reworded lines, nonsense lines and nonsense sheets.")
    parser.add_argument("--part", action="append", choices=graphBenchmark.PARTS, help="measure only this part; can be given more than once")
    parser.add_argument("--most", type=int, default=10**6, help="stop each list of changed lines after this many; a later run goes on from there")
    parser.add_argument("--at-once", type=int, default=1, help="questions the model answers side by side; the picture reader then leaves the graphics card to make room")
    parser.add_argument("--score", action="store_true", help="only score what has been measured")
    parser.add_argument("--all", action="store_true", help="every part and every line, which is also what happens without options")
    parser.add_argument("--lora", default="", metavar="NAME", help="use a trained adapter named in source.json")
    options = parser.parse_args(arguments)
    if options.all and (options.part or options.most < 10**6):
        parser.error("--all measures everything, so leave out --part and --most")
    run = graphBenchmark.fingerprint(options.lora)
    if not options.score:
        changes = dict(questionsAtOnce=options.at_once, mmprojOffload=False) if options.at_once > 1 else {}
        try:
            with LocalServer(lora=options.lora or None, **changes) as server:
                for progress in graphBenchmark.measure(server, options.part or graphBenchmark.PARTS, options.most, run):
                    print(progress, flush=True)
        except ModelUnavailable as problem:
            raise SystemExit(str(problem)) from None
    print(json.dumps(graphBenchmark.score(run), indent=1))
    print("Region II beside COA's summaries:", json.dumps(regionTwoScore.run()["outcomes"], indent=1))


def unknown_captions(arguments):
    from sampaguita.discovery.unknownCaptions import development

    report = development()
    print(report["captions"], "captions", report["rows"], "rows", len(report["clusters"]), "clusters")


def stress_test(arguments):
    from verification.checks.layoutStress import run, run_part

    if arguments[:1] == ["--part"]:
        run_part(int(arguments[1]), int(arguments[2]), arguments[3])
    else:
        run()
