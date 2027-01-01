import json
from collections import Counter


def observations(arguments):
    from sampaguita.model.observationTypes import OBSERVATIONS
    from sampaguita.pdfReview.auditObservations import build

    records, missing = build()
    OBSERVATIONS.write_text(
        "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records), encoding="utf8", newline="\n"
    )
    print(len(records), "observations;", len(missing), "reports without a readable list:", ", ".join(missing))


def observation_types(arguments):
    from sampaguita.model.observationTypes import choose

    print(dict(Counter(item["type"] for item in choose().values()).most_common()))


def owner_questions(arguments):
    from sampaguita.model.ownerQuestions import build

    print(dict(Counter(question["kind"] for question, _ in build())))
    teach_page([])


def teach_page(arguments):
    from sampaguita.reports.builders.questionPage import write

    print("Open", write().resolve())


def feedback(arguments):
    from sampaguita.model.ownerQuestions import agreement, take_answers

    if len(arguments) != 1:
        raise SystemExit("usage: run.py feedback ANSWERS (the file saved by the Teach page)")
    records = take_answers(arguments[0])
    for kind, words in (("meaning", "statement lines"), ("problem", "COA findings")):
        result = agreement(records, kind)
        print(f"{words}: agreed with the model on {result['agreed']} of {result['answered']}")


def compare_answers(arguments):
    from sampaguita.reports.builders.answerKeyReport import compare
    from sampaguita.reports.builders.panelReading import read_panel
    from sampaguita.reports.builders.reviewFindings import all_findings

    print(json.dumps(compare(all_findings(read_panel())), ensure_ascii=False, indent=1))


def town_history(arguments):
    from sampaguita.accounting.townHistory import review

    records = review()
    print(len(records), "town-years ranked against their own history")
