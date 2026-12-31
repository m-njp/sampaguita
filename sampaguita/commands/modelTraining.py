"""Model commands for Sampaguita 2.5P: training rows, the Qwen classifier, development rounds, gates and explanations."""

import argparse
import json
from collections import Counter
from pathlib import Path


def classifier(arguments):
    """run.py classifier --smoke | --train | --score ROWS (runs in .venv-neural)"""
    from sampaguita.model.qwenClassifier import main

    main(arguments)


def training_rows(arguments):
    """run.py training-rows [--out FILE]"""
    from sampaguita.model import trainingRows

    parser = argparse.ArgumentParser(prog="run.py training-rows", description=trainingRows.__doc__)
    parser.add_argument("--out", type=Path, default=trainingRows.ROWS)
    options = parser.parse_args(arguments)
    rows = trainingRows.build(options.out)
    print("rows", len(rows), "out", options.out)
    for role in ("position", "performance"):
        roleRows = [row for row in rows if row["role"] == role]
        print(role, len(roleRows), "labelled", sum(bool(row["label"]) for row in roleRows))
        print("  ", dict(Counter(row["label"] for row in roleRows if row["label"]).most_common()))


def challenge_rows(arguments):
    """run.py challenge-rows [--tag TAG] [--rows FILE]"""
    from sampaguita.model import challengeRows

    parser = argparse.ArgumentParser(prog="run.py challenge-rows", description=challengeRows.__doc__)
    parser.add_argument("--tag", default="")
    parser.add_argument("--rows", type=Path, default=None)
    options = parser.parse_args(arguments)
    challengeRows.build(tag=options.tag, rowsPath=options.rows)


def develop(arguments):
    """run.py develop [ARM ...]"""
    from sampaguita.model.developmentRun import develop as develop_arms

    develop_arms(tuple(arguments) or ("rules", "v25p"))


def gates(arguments):
    """run.py gates"""
    from sampaguita.model.modelGates import gates as score_gates

    print(json.dumps({name: gate["passed"] for name, gate in score_gates().items()}, indent=1))


def learning_gates(arguments):
    """run.py learning-gates"""
    from sampaguita.model.learningGates import run

    print(json.dumps(run(), indent=1, default=str)[:6000])


def explain(arguments):
    """run.py explain --prepare | --generate | --ground | --assemble [--out FILE]"""
    from sampaguita.model.auditExplainer import main

    main(arguments)


def unknown_captions(arguments):
    """run.py unknown-captions"""
    from sampaguita.discovery.unknownCaptions import development

    developmentReport = development()
    print(developmentReport["captions"], "captions", developmentReport["rows"], "rows", len(developmentReport["clusters"]), "clusters")


def reader_pages(arguments):
    """run.py reader-pages"""
    from sampaguita.model.statementPages import build

    print(len(build()), "pages")


def reader(arguments):
    """run.py reader --train [FOLD ...] | --challenges | --score PAGES OUT (neural environment)"""
    from pathlib import Path

    from sampaguita.model import statementReader

    if arguments[:1] == ["--train"]:
        statementReader.train([int(fold) for fold in arguments[1:]] or range(statementReader.SPLITS))
    elif arguments == ["--challenges"]:
        statementReader.score_challenges()
    elif arguments[:1] == ["--score"] and len(arguments) == 3:
        statementReader.score(Path(arguments[1]), Path(arguments[2]))
    else:
        raise SystemExit("usage: run.py reader --train [FOLD ...] | --challenges | --score PAGES OUT")


def reader_challenges(arguments):
    """run.py reader-challenges [--build]"""
    from sampaguita.model import readerChallenges

    if arguments == ["--build"]:
        print(readerChallenges.build())
        return
    result = readerChallenges.compare()
    for name, item in result["challenges"].items():
        for side in ("reader", "deployed"):
            print(f"{name:18} {side:9}", json.dumps(item.get(side)))
    print(json.dumps(result["audited"])[:2500])
    print(json.dumps(result["gates"], indent=1))
