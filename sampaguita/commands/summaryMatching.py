import argparse


def matcher_rows(arguments):
    from sampaguita.model import summaryMentions

    argparse.ArgumentParser(prog="run.py matcher-rows", description="Collect the amounts of the Executive Summaries and the workbook lines they can belong to.").parse_args(arguments)
    summaryMentions.build()


def matcher(arguments):
    from sampaguita.model import summaryRules

    parser = argparse.ArgumentParser(prog="run.py matcher", description="Match the amounts of the Executive Summaries to workbook lines by fixed rules.")
    parser.add_argument("--towns", default="setting", choices=("setting", "sealed"), help="which towns to score")
    summaryRules.score(parser.parse_args(arguments).towns)


def matcher_bar(arguments):
    from sampaguita.model import matchingScores

    parser = argparse.ArgumentParser(prog="run.py matcher-bar", description="Set how sure a system must be, on the setting towns.")
    parser.add_argument("systems", nargs="+")
    for system in parser.parse_args(arguments).systems:
        matchingScores.set_bar(system)
