"""Follow one published fiscal year through Executive Summaries. Standard library only."""

import csv
import hashlib
from collections import Counter
from decimal import Decimal
from pathlib import Path

ACCOUNTS = ("assets", "liabilities", "equity")


def require(test, reason):
    if not test:
        raise ValueError(reason)


def read(folder, name):
    with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as fileStream:
        return list(csv.DictReader(fileStream))


def changes(rows):
    index = {(record["town"], int(record["year"]), record["line"]): record for record in rows}
    require(len(index) == len(rows), "Duplicate report row")
    for (town, year, line), record in index.items():
        if record["status"] != "arithmetic conflict":
            continue
        following = index.get((town, year + 1, line), {})
        implied = Decimal(record["prior"]) + Decimal(record["change"])
        reprint = following.get("prior", "")
        delta = after = ""
        if not following:
            result = "no following report"
        elif not reprint:
            result = "reading held"
        else:
            delta = Decimal(reprint) - Decimal(record["current"])
            after = Decimal(reprint) - implied
            result = (
                "amount repeated"
                if delta == 0
                else "revision reconciles"
                if after == 0
                else "revision still conflicts"
            )
        later = [
            laterRecord
            for (location, publication, account), laterRecord in index.items()
            if location == town and publication > year and account == line
        ]

        def refs(group):
            return " | ".join(
                laterRecord["year"] + " p. " + laterRecord["page"]
                for laterRecord in sorted(group, key=lambda record: record["year"])
            )

        yield {
            field: record[field]
            for field in (
                "town",
                "year",
                "line",
                "file",
                "sha256",
                "page",
                "raw",
                "prior",
                "current",
                "change",
                "computed",
                "residual",
                "repeat",
                "previous_file",
                "previous_page",
                "previous_change",
            )
        } | {
            "implied_current": str(implied),
            "next_file": following.get("file", ""),
            "next_sha256": following.get("sha256", ""),
            "next_page": following.get("page", ""),
            "next_raw": following.get("raw", ""),
            "reprint": reprint,
            "revision": str(delta),
            "remaining": str(after),
            "outcome": result,
            "next_change_check": following.get("status", ""),
            "later_conflicts": refs(
                laterRecord for laterRecord in later if laterRecord["status"] == "arithmetic conflict"
            ),
            "later_same_change": refs(
                laterRecord
                for laterRecord in later
                if laterRecord["computed"] and Decimal(laterRecord["change"]) == Decimal(record["change"])
            ),
            "later_reports": str(len(later)),
        }


def positions(rows, cols, review):
    lines = {(row["town"], int(row["year"]), row["line"]): row for row in rows}
    index = {(column["town"], int(column["year"]), column["side"]): column for column in cols}
    require(len(cols) == len(index), "Duplicate position column")
    groups = Counter(
        (town, year - int(side == "prior")) for (town, year, side), column in index.items() if column["status"] == "difference"
    )
    for (town, groupYear), count in sorted(groups.items()):
        event = {"town": town, "year": str(groupYear), "flagged_columns": str(count)}
        for prefix, year, side in (("first", groupYear, "current"), ("later", groupYear + 1, "prior")):
            column = index.get((town, year, side), {})
            values = {field: column.get(field, "") for field in ("file", "pages", "residual", *ACCOUNTS)}
            values["sha256"] = lines.get((town, year, "assets"), {}).get("sha256", "")
            values["reading"] = column.get("status", "no report")
            if column.get("status") == "held" and (town, year, side) in review:
                # Only a separately transcribed missing cell may supplement a held column.
                source = review[town, year, side]
                require(source["pages"] == column["pages"], "Different review page")
                for account in ACCOUNTS:
                    if values[account]:
                        require(values[account] == source[account], "Review conflicts with parsed cell")
                    else:
                        line = lines[town, year, account]
                        require(
                            line["printed"] == "left"
                            and side == "current"
                            and f"{Decimal(source[account]):,.2f}" in line["raw"],
                            "Unverified supplemental balance",
                        )
                        values[account] = source[account]
                values["residual"] = str(
                    Decimal(values["assets"]) - Decimal(values["liabilities"]) - Decimal(values["equity"])
                )
                values["reading"] = "visual supplement"
            event.update({prefix + "_" + field: value for field, value in values.items()})
        firstResidual, laterResidual = event["first_residual"], event["later_residual"]
        for account in ACCOUNTS:
            event[account + "_revision"] = (
                str(Decimal(event["later_" + account]) - Decimal(event["first_" + account])) if firstResidual and laterResidual else ""
            )
        if not event["first_file"]:
            result = "no original report"
        elif not event["later_file"]:
            result = "no following report"
        elif not firstResidual or not laterResidual:
            result = "reading held"
        elif Decimal(firstResidual) == 0:
            result = "new comparative mismatch"
        elif Decimal(laterResidual) == 0:
            result = "later balanced"
        elif all(Decimal(event[account + "_revision"]) == 0 for account in ACCOUNTS):
            result = "same figures repeated"
        else:
            result = "revised and unbalanced"
        yield event | {"outcome": result}


def visual(rows, cols, refs):
    byDocument = {(row["town"], row["year"], row["line"]): row for row in rows}
    byColumn = {(column["town"], column["year"], column["side"]): column for column in cols}
    sample = read(refs, "visualChecks")
    docs = {year: min(row["sha256"] for row in rows if row["year"] == year) for year in {row["year"] for row in rows}}
    for sampleRow in sample:
        row = next(row for row in rows if row["sha256"] == docs[sampleRow["year"]] and sampleRow["line"] == row["line"])
        yield {
            "test": "frozen PDF sample",
            "file": row["file"],
            "page": sampleRow["page"],
            "field": sampleRow["line"],
            "result": "match"
            if all(
                (Decimal(row[field]) == Decimal(value) if field in ("left", "right", "change") and value and row[field] else row[field] == value)
                for field, value in sampleRow.items()
            )
            else "different",
        }
    for sampleRow in read(refs, "followupAmounts"):
        row = byDocument[sampleRow["town"], sampleRow["year"], sampleRow["line"]]
        require(row["page"] == sampleRow["page"], "Follow-up page")
        yield {
            "test": "next comparative",
            "file": row["file"],
            "page": sampleRow["page"],
            "field": sampleRow["line"],
            "result": ("match" if row["prior"] else "held") if row["prior"] == sampleRow["prior"] else "different",
        }
    for sampleRow in read(refs, "followupPositions"):
        row = byColumn[sampleRow["town"], sampleRow["year"], sampleRow["side"]]
        require(row["pages"] == sampleRow["pages"], "Position page")
        for account in ACCOUNTS:
            yield {
                "test": "position cell",
                "file": row["file"],
                "page": sampleRow["pages"].split(" / ")[ACCOUNTS.index(account)],
                "field": sampleRow["side"] + " " + account,
                "result": "held" if not row[account] else "match" if row[account] == sampleRow[account] else "different",
            }


def replay(root, refs):
    for name, digest in (
        ("visualChecks", "5b20fbfd2c0f3f1dbd28476df3db00a9f451d55cf4ae8607bfb6a1a8b57183bd"),
        ("followupPositions", "192fa77dc4531698987f815b66b62c5a5b334e132d24960f4fb9e884e43bb3e4"),
        ("followupAmounts", "ec61db75355a5ab88557ee2e1bf26076b70f1d6b5b45b60179080c809c235381"),
    ):
        require(
            hashlib.sha256((refs / (name + ".csv")).read_bytes()).hexdigest() == digest,
            "Changed PDF review " + name,
        )
    lines = read(root, "summary_lines")
    cols = read(root, "summary_position")
    review = {(row["town"], int(row["year"]), row["side"]): row for row in read(refs, "followupPositions")}
    return {
        "change_traces": list(changes(lines)),
        "balance_traces": list(positions(lines, cols, review)),
        "pdf_visual": list(visual(lines, cols, refs)),
    }


def verify(root, refs):
    if __package__:
        from verification.packages.verifyPublishedSummaries import verify_pdf
    else:
        from verifyPublishedSummaries import verify_pdf

    verify_pdf(root)
    for name, rows in replay(root, refs).items():
        require(rows == read(root, name), f"Changed results in {name}")
        print(name, Counter(row.get("outcome") or row["result"] for row in rows))
    require(
        sum(int(row["flagged_columns"]) for row in read(root, "balance_traces"))
        == sum(row["status"] == "difference" for row in read(root, "summary_position")),
        "Missing position cases",
    )
    require(
        all(row["result"] != "different" for row in read(root, "pdf_visual")),
        "Review new reading differences",
    )


if __name__ == "__main__":
    import sys

    root = Path(__file__).resolve().parent
    for line in (root / "SHA256SUMS.txt").read_text().splitlines():
        digest, name = line.split("  ", 1)
        require(hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, "Changed file " + name)
    sys.path.insert(0, str(root))
    verify(root, root)
