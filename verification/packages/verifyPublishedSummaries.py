"""Recheck the Executive Summary amounts, changes and balances. Requires Python only."""

import csv
import hashlib
from decimal import Decimal
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(root, name):
    with (root / (name + ".csv")).open(encoding="utf-8-sig", newline="") as fileStream:
        return list(csv.DictReader(fileStream))


def verify_pdf(root):
    lines = read(root, "summary_lines")
    index = {(lineRecord["town"], int(lineRecord["year"]), lineRecord["line"]): lineRecord for lineRecord in lines}
    require(len(index) == len(lines), "Duplicate summary lines")
    for (town, year, line), lineRecord in index.items():
        old = index.get((town, year - 1, line))
        if lineRecord["current"]:
            require(
                lineRecord["printed"] in ("left", "right")
                and lineRecord["current"] == lineRecord[lineRecord["printed"]]
                and lineRecord["prior"] == lineRecord["right" if lineRecord["printed"] == "left" else "left"],
                "Summary header mismatch",
            )
        if lineRecord["computed"]:
            change = Decimal(lineRecord["current"]) - Decimal(lineRecord["prior"])
            residual = change - Decimal(lineRecord["change"])
            require(
                change == Decimal(lineRecord["computed"]) and residual == Decimal(lineRecord["residual"]),
                "Printed change mismatch",
            )
            status = (
                "exact"
                if not residual
                else "reverse sign fits"
                if change == -Decimal(lineRecord["change"])
                else "centavo"
                if abs(residual) == Decimal(".01")
                else "arithmetic conflict"
            )
            require(lineRecord["status"] == status, "Summary classification mismatch")
        if lineRecord["revision"]:
            require(
                old
                and lineRecord["previous_file"] == old["file"]
                and lineRecord["previous_page"] == old["page"]
                and Decimal(lineRecord["prior"]) - Decimal(old["current"]) == Decimal(lineRecord["revision"]),
                "Comparative mismatch",
            )
        repeat = bool(
            old
            and lineRecord["status"] == "arithmetic conflict"
            and old["status"] == "exact"
            and Decimal(lineRecord["change"])
            and Decimal(lineRecord["change"]) == Decimal(old["change"])
        )
        require(str(repeat) == lineRecord["repeat"], "Repeat mismatch")
    positions = read(root, "summary_position")
    require(len(positions) == 2 * sum(line["line"] == "assets" for line in lines), "Position coverage")
    for lineRecord in positions:
        terms = [
            index[lineRecord["town"], int(lineRecord["year"]), line][lineRecord["side"]]
            for line in ("assets", "liabilities", "equity")
        ]
        require(terms == [lineRecord[field] for field in ("assets", "liabilities", "equity")], "Position inputs")
        if "" in terms:
            require(lineRecord["status"] == "held" and not lineRecord["residual"], "Missing balance")
        else:
            change = Decimal(terms[0]) - Decimal(terms[1]) - Decimal(terms[2])
            require(
                change == Decimal(lineRecord["residual"]) and lineRecord["status"] == ("difference" if change else "balanced"),
                "Position mismatch",
            )
    print(
        "Summary lines",
        len(lines),
        "repeated conflicting changes",
        sum(lineRecord["repeat"] == "True" for lineRecord in lines),
    )


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    for line in (root / "SHA256SUMS.txt").read_text().splitlines():
        digest, name = line.split("  ", 1)
        require(hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, "Changed file " + name)
    verify_pdf(root)
