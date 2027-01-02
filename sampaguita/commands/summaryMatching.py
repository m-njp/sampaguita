import argparse


def matcher_rows(arguments):
    from sampaguita.model import summaryMentions

    argparse.ArgumentParser(prog="run.py matcher-rows", description="Collect the amounts of the Executive Summaries and the workbook lines they can belong to.").parse_args(arguments)
    summaryMentions.build()


def matcher(arguments):
    parser = argparse.ArgumentParser(prog="run.py matcher", description="Train the summary matcher or score towns with it. Runs in the neural environment.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--train", metavar="NAME", help="train on the training towns and save under this name")
    action.add_argument("--score", metavar="NAME", help="score with a trained matcher, or with 'untrained' or 'rules'")
    parser.add_argument("--recipe", default="upper", choices=("upper", "all"), help="which layers learn")
    parser.add_argument("--rounds", type=int, default=6, help="how often the training amounts are seen")
    parser.add_argument("--towns", default="setting", choices=("setting", "sealed"), help="which towns to score")
    options = parser.parse_args(arguments)
    if options.score == "rules":
        from sampaguita.model import summaryRules

        summaryRules.score(options.towns)
        return
    from sampaguita.model import summaryMatcher

    if options.train:
        summaryMatcher.train(options.train, options.recipe, options.rounds)
    elif options.score == "untrained":
        summaryMatcher.score_untrained(options.towns)
    else:
        summaryMatcher.score_saved(options.score, options.towns)


def matcher_bar(arguments):
    from sampaguita.model import matchingScores

    parser = argparse.ArgumentParser(prog="run.py matcher-bar", description="Set how sure a system must be, on the setting towns.")
    parser.add_argument("systems", nargs="+")
    for system in parser.parse_args(arguments).systems:
        matchingScores.set_bar(system)
