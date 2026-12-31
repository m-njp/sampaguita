"""Verify the extracted revision package with Python's standard library."""

import csv
import hashlib
from decimal import Decimal
from pathlib import Path

if __package__:
    from sampaguita.pdfReview.revisionTraces import compare, index, interpret, require, trace
else:
    from trace_revisions import compare, index, interpret, require, trace


MEMBERS = {
    "Phase-F.html",
    "revisions.csv",
    "amount_checks.csv",
    "net_checks.csv",
    "review.csv",
    "passages.csv",
    "summary_lines.csv",
    "e_cases.csv",
    "e_readings.csv",
    "Phase-F.md",
    "f_visual.csv",
    "verify_f.py",
    "trace_revisions.py",
    "narratives.py",
}


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def strings(rows):
    return [{key: "" if value is None else str(value) for key, value in row.items()} for row in rows]


def verify(root):
    remaining = MEMBERS.copy()
    for line in (root / "SHA256SUMS.txt").read_text(encoding="utf8").splitlines():
        digest, name = line.split("  ", 1)
        require(name in remaining, "Unexpected or duplicate checksum for " + name)
        remaining.remove(name)
        require(
            hashlib.sha256((root / name).read_bytes()).hexdigest() == digest,
            "Changed file " + name,
        )
    require(not remaining, "Missing checksums: " + ", ".join(sorted(remaining)))
    tables = index(read(root / "summary_lines.csv"))
    nets = read(root / "net_checks.csv")
    for row in nets:
        table = tables[row["town"], int(row["year"])]
        side = row["side"]
        income, expense = (table[line][side] for line in ("revenue", "expenses"))
        require((income, expense) == (row["income"], row["expense"]), "wrong net input")
        computed = Decimal(income) - Decimal(expense)
        require(
            computed == Decimal(row["computed"])
            and computed - Decimal(row["printed"]) == Decimal(row["residual"]),
            "incorrect net residual",
        )
    rows = list(trace(tables, read(root / "e_cases.csv"), nets))
    interpret(rows, read(root / "review.csv"))
    require(strings(rows) == read(root / "revisions.csv"), "changed trace")
    checks = list(compare(rows, read(root / "e_readings.csv"), read(root / "f_visual.csv")))
    require(strings(checks) == read(root / "amount_checks.csv"), "changed amount tests")
    require(all(check["outcome"] == "match" for check in checks), "source check incomplete or different")
    print(
        f"Verified {len(rows)} revisions, {len(checks)} source checks and {len(nets)} net calculations."
    )


if __name__ == "__main__":
    verify(Path(__file__).resolve().parent)
