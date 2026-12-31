"""Checks of the published columns alone. No workbook-selected values or signed-off labels."""

import json
from collections import defaultdict
from decimal import Decimal

from sampaguita.core.shared import ARCHIVE, CACHE, read, save
from sampaguita.pdfReview.scopeChecks import candidates


def reading(row):
    if (
        row["selection"] != "unique reading"
        or row["printed"] not in ("left", "right")
        or row["unit"] != "PHP assumed"
        or row["extraction"] != "pair"
    ):
        return None
    left, right = Decimal(row["left"]), Decimal(row["right"])
    return (left, right) if row["printed"] == "left" else (right, left)


def calculate(rows, hits):
    groups = defaultdict(set)
    amountsByLine = defaultdict(set)
    for candidate in hits:
        if candidate.get("left") and candidate.get("right"):
            amountsByLine[candidate["file"], candidate["line"]].add(
                (candidate["page"], candidate["printed"], candidate["left"], candidate["right"])
            )
            groups[
                candidate["file"],
                candidate["line"],
                candidate["page"],
                candidate["printed"],
                candidate["left"],
                candidate["right"],
                candidate["change"],
            ].add(candidate["reader"])
    ledger = {}
    for record in rows:
        pair = reading(record)
        if (
            record["selection"] == "exact arithmetic breaks tie"
            and len(amountsByLine[record["file"], record["line"]]) == 1
        ):
            pair = reading(record | {"selection": "unique reading"})
        readers = groups[
            record["file"],
            record["line"],
            record["page"],
            record["printed"],
            record["left"],
            record["right"],
            record["change"],
        ]
        dual = readers == {"text", "geometry"}
        status = "unresolved reading" if not pair else "change unavailable"
        computedChange = residual = ""
        if pair and record["selection"] != "unique reading":
            status = "change tie held"
        elif pair and record["change"]:
            computedChange = pair[0] - pair[1]
            printedChange = Decimal(record["change"])
            residual = computedChange - printedChange
            status = (
                "exact"
                if not residual
                else "reverse sign fits"
                if computedChange == -printedChange
                else "centavo"
                if abs(residual) == Decimal(".01")
                else "arithmetic conflict"
            )
        key = record["town"], int(record["year"]), record["line"]
        if key in ledger:
            raise ValueError(key)
        ledger[key] = record | {
            "dual_reader": dual,
            "current": pair[0] if pair else "",
            "prior": pair[1] if pair else "",
            "computed": computedChange,
            "residual": residual,
            "status": status,
        }
    positions = []
    for (town, year, line), record in ledger.items():
        previous = ledger.get((town, year - 1, line))
        record.update(
            previous_file="",
            previous_page="",
            previous_current="",
            previous_change="",
            revision="",
            repeat=False,
        )
        if previous:
            record.update(
                previous_file=previous["file"],
                previous_page=previous["page"],
                previous_current=previous["current"],
                previous_change=previous["change"],
            )
            if record["prior"] != "" and previous["current"] != "":
                record["revision"] = record["prior"] - previous["current"]
            record["repeat"] = bool(
                record["status"] == "arithmetic conflict"
                and previous["status"] == "exact"
                and Decimal(record["change"]) != 0
                and Decimal(record["change"]) == Decimal(previous["change"])
            )
        if line != "assets":
            continue
        items = [ledger.get((town, year, account)) for account in ("assets", "liabilities", "equity")]
        for side in ("current", "prior"):
            amounts = [entry[side] if entry else "" for entry in items]
            delta = amounts[0] - amounts[1] - amounts[2] if "" not in amounts else ""
            positions.append(
                {
                    "town": town,
                    "year": year,
                    "file": record["file"],
                    "side": side,
                    "pages": " / ".join(entry["page"] if entry else "" for entry in items),
                    "assets": amounts[0],
                    "liabilities": amounts[1],
                    "equity": amounts[2],
                    "residual": delta,
                    "status": "held" if delta == "" else "balanced" if delta == 0 else "difference",
                }
            )
    return list(ledger.values()), positions


def report(cache=CACHE, output=ARCHIVE):
    from sampaguita.reports.builders.summaryPage import render

    ledger, positions = calculate(read(output / "pairs.csv"), read(output / "candidates.csv"))
    save("summary_lines", ledger, folder=output)
    save("summary_position", positions, folder=output)
    with (cache / "pages.jsonl").open(encoding="utf8") as stream:
        leads = list(candidates(json.loads(line) for line in stream))
    save("fund_contrasts", leads, ("town", "year", "file", "sha256", "page", "excerpt"), folder=output)
    render(output, ledger, positions, leads)
