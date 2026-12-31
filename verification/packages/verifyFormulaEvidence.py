"""Standalone arithmetic review of the formula evidence package, requiring only standard Python."""

import csv
import json
import re
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from pathlib import Path


def load(folder, name):
    with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as fileStream:
        return list(csv.DictReader(fileStream))


def caption_status(row, line, cells):
    caption = re.split(r"\d", row, maxsplit=1)[0].lower()
    if (
        re.search(r"\b(?:exclud\w*|except|not|without)\b", caption)
        or not re.search(r"\binclud(?:e|es|ing|ed)\b", caption)
        or not re.search(r"\b(?:subsid\w*|transfer\w*)\b", caption)
    ):
        return "arithmetic only"
    if (
        line == "revenue"
        and "from other funds" in caption
        and re.search(r"\bfrom (?:nga|lgu)\b", cells.lower())
    ):
        return "category conflict"
    return "category stated"


PRIORITY = ("review source text", "category conflict", "arithmetic only", "category stated")


def check_lines(root, accepted):
    records = {(record["pdf"], record["period"]): record for record in accepted}
    evidence = load(root, "line_evidence")
    entries = {(entry["file"], entry["line"], entry["period"]): entry for entry in evidence}
    if len(entries) != len(evidence):
        raise ValueError("Duplicate supporting line")
    ledger = load(root, "gap_review")
    full = Counter()
    for ledgerRow in ledger:
        line = ledgerRow["line"]
        flags = ledgerRow["flagged"].split()
        covered = [period for period in flags if line in ("revenue", "expenses") and (ledgerRow["file"], period) in records]
        outcome = (
            "outside performance"
            if line not in ("revenue", "expenses")
            else "all flagged amounts reconcile"
            if covered and covered == flags
            else "some flagged amounts reconcile"
            if covered
            else "open"
        )
        if (
            ledgerRow["assessment"] != outcome
            or covered != ledgerRow["reconciled"].split()
            or ledgerRow["direct_link"] != "not established"
        ):
            raise ValueError("Incorrect coverage or attribution")
        levels = []
        for period in covered:
            record = records[ledgerRow["file"], period]
            entry = entries.pop((ledgerRow["file"], line, period), None)
            role = "net" if record["record"] == "net" else "in" if line == "revenue" else "out"
            gap = record["revenue_gap" if line == "revenue" else "expense_gap"]
            if not entry or not all(
                (
                    entry["workbook"] == record["workbook"] == ledgerRow["workbook"],
                    entry["sheet"] == record["sheet"] == ledgerRow["sheet"],
                    entry["pdf_row"] == record[line + "_raw"],
                    entry["page"] == record[line + "_page"] == ledgerRow["page"],
                    entry["pdf_sha256"] == record["pdf_sha256"],
                    entry["workbook_sha256"] == record["workbook_sha256"],
                    entry["base_cell"]
                    == record[line + "_cell"]
                    == ledgerRow["current_cell" if period == "C" else "prior_cell"],
                    entry["base_formula"] == record[line + "_formula"],
                    entry["closing_cell"] == record["closing_cell"],
                    entry["base"] == record[line + "_base"],
                    entry["adjustment_cells"] == record[role + "_cells"],
                    entry["adjustment_role"] == role,
                    entry["printed_total"] == record["pdf_" + line],
                    entry["closing_formula"] == record["closing_formula"],
                    entry["direct_link"] == "not established",
                    Decimal(entry["residual"]) == 0,
                    Decimal(entry["difference"]) == Decimal(gap) == Decimal(entry["printed_total"]) - Decimal(entry["base"]),
                    Decimal(gap) == Decimal(ledgerRow[("current" if period == "C" else "prior") + "_pdf_minus_book"]),
                )
            ):
                raise ValueError("Incomplete or inconsistent line evidence")
            status = (
                caption_status(entry["pdf_row"], line, entry["adjustment_cells"])
                if entry["pdf_row_found"] == "True"
                else "review source text"
            )
            if entry["classification"] != status:
                raise ValueError("Unsupported caption classification")
            levels.append(status)
        if levels:
            level = min(levels, key=PRIORITY.index)
            if ledgerRow["evidence"] != level:
                raise ValueError("Unsupported line classification")
            if flags == covered:
                full[level] += 1
    if entries:
        raise ValueError("Orphan supporting line")
    return Counter(ledgerRow["assessment"] for ledgerRow in ledger), full


def review(root):
    records = load(root, "reconciliation")
    checks = load(root, "transfer_checks")
    indexed = defaultdict(lambda: defaultdict(list))
    for row in checks:
        if (
            row["match"] != "True"
            or row["expected"] != row["reread"]
            or row["formula"] != row["formula_reread"]
        ):
            raise ValueError(row["workbook"] + row["cell"])
        if row["result"].startswith("verified"):
            if row["role"] == "closing" and row["formula"] and row["recalculated"] != row["expected"]:
                raise ValueError("Closing formula " + row["cell"])
            indexed[row["workbook"], row["period"], row["sheet"]][row["role"]].append(Decimal(row["reread"]))
    accepted = [record for record in records if record["result"].startswith("verified")]
    for record in accepted:
        for account in ("revenue", "expenses"):
            items = json.loads(record[account + "_items"])
            amount = sum(Decimal(amount) for amount, _ in items.values())
            displayed = (
                amount if abs(amount) >= Decimal("1e13") else Decimal(format(float(amount), ".15g"))
            ).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            if not items or displayed != Decimal(record[account + "_base"]):
                raise ValueError("Component mismatch")
        legs = indexed[record["workbook"], record["period"], record["sheet"]]
        if (
            record["scope"] != "consolidated"
            or not record["scope_cells"]
            or record["other_adjustments"]
            or record["basis_ok"] != "True"
        ):
            raise ValueError("Unsupported scope or basis")
        if record["record"] == "directional" and legs["in"] and legs["out"] and not legs["net"]:
            inflow = sum(legs["in"])
            out = sum(map(abs, legs["out"]))
        elif record["record"] == "net" and len(legs["net"]) == 1 and not (legs["in"] or legs["out"]):
            net = legs["net"][0]
            inflow, out = max(net, 0), max(-net, 0)
        else:
            raise ValueError("Incomplete transfer evidence")
        revenue, expenses = Decimal(record["pdf_revenue"]), Decimal(record["pdf_expenses"])
        if (
            Decimal(record["revenue_base"]) + inflow != revenue
            or Decimal(record["expenses_base"]) + out != expenses
            or legs["closing"] != [revenue - expenses]
            or Decimal(record["closing"]) != revenue - expenses
            or not (inflow or out)
        ):
            raise ValueError("Cannot reproduce " + record["workbook"] + " " + record["period"])
    gaps, full = check_lines(root, accepted)
    return {
        "Flagged lines with all differences matched arithmetically": gaps[
            "all flagged amounts reconcile"
        ],
        "Flagged lines with some differences matched arithmetically": gaps[
            "some flagged amounts reconcile"
        ],
        "Performance lines still open": gaps["open"],
        "Balance sheet lines outside this test": gaps["outside performance"],
        **{"All differences matched / " + priority: full[priority] for priority in PRIORITY},
        "Report periods independently recomputed": len(accepted),
        "Distinct reports with a reconciliation": len({record["pdf"] for record in accepted}),
        "Cells independently reread": len(checks),
        "Closing formulas recomputed in accepted periods": sum(bool(check["recalculated"]) for check in checks),
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    for line in (root / "SHA256SUMS.txt").read_text(encoding="utf8").splitlines():
        checksum, name = line.split("  ", 1)
        if Path(name).name != name or sha256((root / name).read_bytes()).hexdigest() != checksum:
            raise ValueError("Checksum mismatch " + name)
    for label, count in review(root).items():
        print(label, count)
