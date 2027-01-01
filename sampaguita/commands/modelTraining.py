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


def wording_rows(arguments):
    """run.py wording-rows TAG [--details | --judge]"""
    from sampaguita.model import wordingRows
    from sampaguita.model.likelyAnswers import Likely

    parser = argparse.ArgumentParser(prog="run.py wording-rows", description="Training rows in other words for a new model, never for the one in use.")
    parser.add_argument("tag", help="a new folder in artifacts/model")
    step = parser.add_mutually_exclusive_group()
    step.add_argument("--details", action="store_true", help="also teach the details named by account codes as none of the accounts")
    step.add_argument("--judge", action="store_true", help="after training all folds: how sure the model must be to say likely")
    options = parser.parse_args(arguments)
    root = Path("artifacts/model") / options.tag
    if root == wordingRows.PLAIN.parent:
        raise SystemExit("This is the model in use. Choose another name.")
    if options.judge:
        print(json.dumps(dict(phrases=wordingRows.separate(root), bar=Likely.fit(root).bar)))
    else:
        print(json.dumps(wordingRows.build(root / "trainingRows.jsonl", options.details)))


def wording_gates(arguments):
    """run.py wording-gates TAG [--build] [--final]"""
    from sampaguita.model import wordingGates

    parser = argparse.ArgumentParser(prog="run.py wording-gates", description="Judge a model trained on more wording against the one in use.")
    parser.add_argument("tag", help="its folder in artifacts/model")
    parser.add_argument("--build", action="store_true", help="write the test lines; score them with run.py classifier before judging")
    parser.add_argument("--final", action="store_true", help="the sealed final test, which counts only once")
    options = parser.parse_args(arguments)
    root = Path("artifacts/model") / options.tag
    if options.build:
        print(wordingGates.build(root, options.final), "lines in", wordingGates.folder(root, options.final).as_posix())
    else:
        print(json.dumps(wordingGates.judge(root, options.final)["gates"], indent=1))


def pack_model(arguments):
    """run.py pack-model OUT [--folder FOLDER]"""
    from sampaguita.model import releasePackage

    parser = argparse.ArgumentParser(prog="run.py pack-model", description="Write the ZIP a release needs. It publishes nothing.")
    parser.add_argument("out", type=Path, metavar="OUT", help="a new .zip file")
    parser.add_argument("--folder", type=Path, default=Path("artifacts/model/multitaskRecipe"))
    options = parser.parse_args(arguments)
    if options.out.exists():
        raise SystemExit(f"{options.out.as_posix()} already exists")
    print(json.dumps(releasePackage.pack(options.folder, options.out), indent=1))


def develop(arguments):
    """run.py develop [ARM ...]"""
    from sampaguita.model.developmentRun import develop as develop_arms

    develop_arms(tuple(arguments) or ("rules", "v25p"))


def gates(arguments):
    from sampaguita.model.modelGates import gates as score_gates

    print(json.dumps({name: gate["passed"] for name, gate in score_gates().items()}, indent=1))


def learning_gates(arguments):
    from sampaguita.model.learningGates import run

    print(json.dumps(run(), indent=1, default=str)[:6000])


def explain(arguments):
    """run.py explain --prepare | --generate | --ground | --assemble [--out FILE]"""
    from sampaguita.model.auditExplainer import main

    main(arguments)


def unknown_captions(arguments):
    from sampaguita.discovery.unknownCaptions import development

    developmentReport = development()
    print(developmentReport["captions"], "captions", developmentReport["rows"], "rows", len(developmentReport["clusters"]), "clusters")


def reader_pages(arguments):
    from sampaguita.model.statementPages import build

    print(len(build()), "pages")


def reader(arguments):
    """run.py reader --train [FOLD ...] | --challenges [FOLDER] | --score PAGES OUT (neural environment)"""
    from sampaguita.model import statementReader

    parser = argparse.ArgumentParser(prog="run.py reader", description=statementReader.__doc__)
    step = parser.add_mutually_exclusive_group(required=True)
    step.add_argument("--train", type=int, nargs="*", metavar="FOLD")
    step.add_argument("--challenges", type=Path, nargs="?", const=statementReader.ROOT / "challenges", metavar="FOLDER")
    step.add_argument("--score", type=Path, nargs=2, metavar=("PAGES", "OUT"))
    parser.add_argument("--root", type=Path, default=statementReader.ROOT, help="folder of the trained readers")
    parser.add_argument("--recipe", choices=sorted(statementReader.RECIPES), default="upper", help="which layers learn")
    options = parser.parse_args(arguments)
    if options.train is not None:
        statementReader.train(options.train or range(statementReader.SPLITS), options.root, options.recipe)
    elif options.challenges:
        statementReader.score_challenges(options.challenges, options.root)
    else:
        statementReader.score(*options.score, root=options.root)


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
