"""Independent checks of PDF text. No orientation from another source."""

import json
import re
from collections import Counter
from decimal import Decimal

from sampaguita.core.shared import save
from sampaguita.pdfReview.publishedColumnChecks import calculate
from sampaguita.readers.tableLayout import TOKEN, YEARS, clean, parse


def reverse(text, pattern):
    firstMatch, secondMatch, *_ = pattern.finditer(text)
    return text[: firstMatch.start()] + " " + secondMatch[0].strip() + " " + firstMatch[0].strip() + text[secondMatch.end() :]


def stress(rows):
    checks = []
    for row in rows:
        if row["status"] != "exact":
            continue
        before = Decimal(row["current"])
        prior = Decimal(row["prior"])
        for mode in ("unchanged", "both reversed", "header reversed", "data reversed"):
            header = row["header"]
            body = clean(row["raw"])
            if mode in ("both reversed", "header reversed"):
                header = reverse(header, YEARS)
            if mode in ("both reversed", "data reversed"):
                body = reverse(body, TOKEN)
            hit = dict(parse([header, body], int(row["year"]), {}, 1, "text")).get(row["line"])
            reversedOne = mode in ("header reversed", "data reversed")
            target = (prior, before) if reversedOne else (before, prior)
            expected = "reverse sign fits" if reversedOne and prior != before else "exact"
            if hit:
                example = (
                    row
                    | hit
                    | {"page": str(hit["page"]), "selection": "unique reading", "extraction": "pair"}
                )
                actual = calculate([example], [])[0][0]
                passed = (
                    actual["status"] == expected
                    and (actual["current"], actual["prior"]) == target
                    and actual["change"] == Decimal(row["change"])
                )
            else:
                passed = False
            checks.append(
                {
                    "case": mode,
                    "file": row["file"],
                    "page": row["page"],
                    "line": row["line"],
                    "expected": expected,
                    "passed": passed,
                }
            )
    return checks


def notice_search(cache, changes, balances):
    start = {}
    for record in changes + balances:
        start[record["town"]] = min(start.get(record["town"], int(record["year"])), int(record["year"]))
    wording = re.compile(
        r"\b(?:errat(?:a|um)|restat\w+|as corrected|corrected figures|(?:comparative|previous year|prior year|published|as reported).{0,65}?(?:revis|adjusted|corrected|restat)|(?:revis\w*|adjusted|corrected|restat\w*).{0,65}?(?:comparative|previous year|prior year|published|as reported))",
        re.IGNORECASE,
    )
    with (cache / "pages.jsonl").open(encoding="utf8") as stream:
        for page in map(json.loads, stream):
            if page["town"] not in start or page["year"] <= start[page["town"]]:
                continue
            text = " ".join(page["text"].split())
            for match in wording.finditer(text):
                yield {field: page[field] for field in ("town", "year", "file", "sha256", "page")} | {
                    "context": text[max(0, match.start() - 110) : match.end() + 165]
                }


def run(rows, cache, traces, output):
    controls = stress(rows)
    save("pdf_stress", controls, folder=output)
    save(
        "notice_candidates",
        list(notice_search(cache, traces["change_traces"], traces["balance_traces"])),
        ("file", "page", "context"),
        folder=output,
    )
    print("PDF text controls", Counter((control["case"], control["passed"]) for control in controls))
