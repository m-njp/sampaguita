"""Checks on how safely statements are read and whether their totals add up."""

import json


def broken_totals(arguments):
    """run.py broken-totals"""
    from sampaguita.accounting.brokenTotals import review

    result = review()
    print(json.dumps({name: len(value) if isinstance(value, list) else value for name, value in result.items()}, indent=1))


def stress_test(arguments):
    """run.py stress-test"""
    from verification.checks.layoutStress import run, run_part

    if arguments[:1] == ["--part"]:
        run_part(int(arguments[1]), int(arguments[2]), arguments[3])
    else:
        run()
