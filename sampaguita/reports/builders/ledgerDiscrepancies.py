import json
from decimal import Decimal

from sampaguita.core.shared import CENT, RESULTS

TOP_ANOMALIES = 20


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def peso(amount):
    return "not found" if amount in (None, "") else f"{Decimal(str(amount)).quantize(CENT):,}"


def reciprocal_imbalances(ledger):
    for record in ledger:
        if record["fund"] == "CONSOLIDATED" and record["status"] in ("IMBALANCE", "PARTIAL_IMBALANCE"):
            yield dict(
                id=f"reciprocal|{record['town']}|{record['year']}",
                kind="reciprocal",
                town=record["town"],
                year=int(record["year"]),
                fund="CONSOLIDATED",
                amounts=[record["residual"], record["due_from"], record["due_to"]],
                text=(
                    f"Consolidated Due from Other Funds {peso(record['due_from'])} and Due to Other Funds {peso(record['due_to'])} "
                    f"do not eliminate; residual {peso(record['residual'])} ({record['status']})."
                ),
            )


def reserve_conflicts(ledger):
    for record in ledger:
        if record["status"] in ("CLOSING_BELOW_SENDER", "CONFLICT"):
            yield dict(
                id=f"drrmf|{record['town']}|{record['year']}",
                kind="drrmf",
                town=record["town"],
                year=int(record["year"]),
                fund="TF",
                amounts=[amount for amount in (record.get("residual"), record.get("sender"), record.get("closing")) if amount],
                text=(
                    f"LDRRMF transfer from the General Fund {peso(record.get('sender'))} against the "
                    f"Trust Fund DRRMF closing balance {peso(record.get('closing'))} ({record['status']})."
                ),
            )


def unusual_ratios():
    register = json.loads((RESULTS / "anomalyRanking" / "register.json").read_text(encoding="utf8"))
    towns = {str(record["id"]).split("-")[0]: record["town"] for record in register if record.get("id") and record.get("town")}
    for record in read_lines(RESULTS / "anomalyRanking" / "ranked.jsonl")[:TOP_ANOMALIES]:
        book, year = record["id"].split("-")[:2]
        if book not in towns:
            continue
        top = record["top"][0]
        operands = top.get("operands", [])
        yield dict(
            id=f"anomaly|{record['id']}",
            kind="anomaly",
            town=towns[book],
            year=int(year),
            fund="UNKNOWN",
            accounts=operands,
            amounts=[],
            text=f"Unusual ratio: {top['formula']} is {top['actual']:.4f}, expected {top['expected']:.4f}; operands {', '.join(operands)}.",
        )


def discrepancies():
    ledgers = RESULTS / "sourceLedgers"
    return [
        *reciprocal_imbalances(read_lines(ledgers / "reciprocal.jsonl")),
        *reserve_conflicts(read_lines(ledgers / "drrmf_workbook.jsonl")),
        *unusual_ratios(),
    ]
