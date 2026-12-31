"""Commands for the answer key made from COA's own published observations."""

import json
from collections import Counter


def observations(arguments):
    """run.py observations"""
    from sampaguita.model.observationTypes import OBSERVATIONS
    from sampaguita.pdfReview.auditObservations import build

    records, missing = build()
    OBSERVATIONS.write_text(
        "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records), encoding="utf8", newline="\n"
    )
    print(len(records), "observations;", len(missing), "reports without a readable list:", ", ".join(missing))


def observation_types(arguments):
    """run.py observation-types"""
    from sampaguita.model.observationTypes import choose

    print(dict(Counter(item["type"] for item in choose().values()).most_common()))


def owner_questions(arguments):
    """run.py owner-questions"""
    from sampaguita.model.ownerQuestions import build

    print(dict(Counter(question["kind"] for question, _ in build())))


def feedback(arguments):
    """run.py feedback ANSWERS"""
    from sampaguita.model.ownerQuestions import agreement, take_answers

    if len(arguments) != 1:
        raise SystemExit("usage: run.py feedback ANSWERS (the file saved by the Teach page)")
    records = take_answers(arguments[0])
    for kind, words in (("meaning", "statement lines"), ("problem", "COA findings")):
        result = agreement(records, kind)
        print(f"{words}: agreed with the model on {result['agreed']} of {result['answered']}")


def compare_answers(arguments):
    """run.py answer-key"""
    from sampaguita.reports.builders.answerKeyReport import compare
    from sampaguita.reports.builders.dashboardBuilder import (
        build_unified_findings,
        compute_region1_unsupervised,
    )

    print(json.dumps(compare(build_unified_findings(compute_region1_unsupervised())), ensure_ascii=False, indent=1))


def town_history(arguments):
    """run.py town-history"""
    from sampaguita.accounting.townHistory import review

    records = review()
    print(len(records), "town-years ranked against their own history")
