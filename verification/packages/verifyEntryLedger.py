"""Portable entry ledger checks. Requires only standard Python."""

import csv
import json
import re
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path


def load(root, name):
    with (root / (name + ".csv")).open(encoding="utf-8-sig", newline="") as fileStream:
        return list(csv.DictReader(fileStream))


def require(test, where):
    if not test:
        raise ValueError(f"Evidence mismatch at {where}")


def verify(root):
    if __package__:
        from verification.checks import entryChecks
    else:
        import entry_checks as entryChecks

    source = load(root, "observations")
    index = {(source["town"], int(source["year"]), source["line"], source["period"]): source for source in source}
    require(len(source) == len(index), "duplicate source")
    bridges = {(row["pdf"], row["period"]): row for row in load(root, "reconciliation")}
    reports = {(town, year) for town, year, _, _ in index}
    pairs = {(town, year) for town, year in reports if (town, year - 1) in reports}
    accounts = {"assets", "liabilities", "equity", "revenue", "expenses"}
    rows = load(root, "revisions")
    ids = {(row["town"], int(row["year"]), row["line"]) for row in rows}
    require(
        len(ids) == len(rows) and ids == {(town, year, line) for town, year in pairs for line in accounts}, "pair coverage"
    )
    changed = []
    targets = {}
    states = Counter()
    for sourceRow in rows:
        town, year, line = sourceRow["town"], int(sourceRow["year"]), sourceRow["line"]
        priorClosing, currentOpening, currentClosing = index[town, year - 1, line, "C"], index[town, year, line, "B"], index[town, year, line, "C"]
        require(int(sourceRow["fiscal_year"]) == year - 1 and priorClosing["file"] != currentOpening["file"] == currentClosing["file"], (town, year))
        for key, entry in zip("abc", (priorClosing, currentOpening, currentClosing)):
            require(entry["amount"] == sourceRow[key] and entry["cell"] == sourceRow[key + "_cell"], key)
            if key != "c":
                require(entry["file"] == sourceRow[key + "_pdf"] and entry["page"] == sourceRow[key + "_page"], key)
            if entry["adjustment"]:
                require(Decimal(entry["amount"]) - Decimal(entry["base"]) == Decimal(entry["adjustment"]), (town, year, line))
                if Decimal(entry["adjustment"]):
                    match = bridges[entry["file"], entry["period"]]
                    side = "net" if match["record"] == "net" else "in" if line == "revenue" else "out"
                    require(
                        line in ("revenue", "expenses")
                        and match["result"].startswith("verified")
                        and match[side + "_cells"] == entry["transfer_cells"]
                        and match[line + "_cell"] == entry["cell"]
                        and match["workbook"] == entry["workbook"]
                        and match["sheet"] == entry["sheet"]
                        and abs(Decimal(match[side + "_value"])) == Decimal(entry["adjustment"]),
                        "Transfer entry disagrees with its evidence",
                    )
                    require(
                        entry["transfer_evidence"] in ("arithmetic only", "category stated")
                        and entry["transfer_cells"],
                        "unsupported transfer",
                    )
        for field, later, earlier in (
            ("revision", "b", "a"),
            ("movement", "c", "b"),
            ("total_change", "c", "a"),
        ):
            if sourceRow[later] and sourceRow[earlier]:
                require(Decimal(sourceRow[field]) == Decimal(sourceRow[later]) - Decimal(sourceRow[earlier]), field)
            else:
                require(not sourceRow[field], field)
        ok = all(
            entry["scope"] == "consolidated"
            and entry["scope_cells"]
            and entry["axis"]
            and entry["cell"]
            and entry["base"]
            and "[" not in entry["formula"]
            for entry in (priorClosing, currentOpening)
        )
        require(str(ok) == sourceRow["bases_comparable"], "scope")
        if ok:
            require(Decimal(sourceRow["base_change"]) == Decimal(currentOpening["base"]) - Decimal(priorClosing["base"]), "bases")
            if sourceRow["revision"]:
                adjustmentChange = Decimal(currentOpening["adjustment"] or 0) - Decimal(priorClosing["adjustment"] or 0)
                require(
                    Decimal(sourceRow["presentation_change"]) == adjustmentChange
                    and Decimal(sourceRow["revision"]) == Decimal(sourceRow["base_change"]) + adjustmentChange + Decimal(sourceRow["unresolved"]),
                    "residual",
                )
        else:
            require(
                not any(sourceRow[field] for field in ("base_change", "presentation_change", "unresolved")),
                "scope hold",
            )
        if not sourceRow["revision"]:
            expected = "held reading"
        elif not Decimal(sourceRow["revision"]):
            expected = "same printed amount"
        else:
            changed.append(sourceRow)
            for letter, entry in zip("abc", (priorClosing, currentOpening, currentClosing)):
                targets[town, str(year), line, letter] = (entry["file"], entry["page"], entry["amount"])
            if not ok:
                expected = "insufficient workbook evidence"
            elif not all(entry["adjustment"] for entry in (priorClosing, currentOpening)):
                expected = "unexplained discrepancy"
            elif not Decimal(sourceRow["presentation_change"]):
                expected = "workbook revision"
            elif Decimal(sourceRow["base_change"]):
                expected = "base and presentation changed"
            else:
                expected = "transfer presentation match"
        require(sourceRow["finding"] == expected, (town, year, line))
        if sourceRow["restatement"] != "not established":
            require(
                expected == "workbook revision"
                and currentOpening["decision"] == "as printed"
                and re.search(rf"(?i)\b{year - 1}\s+\(?(?:as )?restated\b", currentOpening["header"]),
                "restatement",
            )
        states[expected] += 1
    require(load(root, "changed") == changed, "changed ledger")
    physical = load(root, "revision_checks")
    for entry in physical:
        key = entry["town"], entry["year"], entry["line"], entry["role"]
        require(targets.pop(key, None) == (entry["file"], entry["page"], entry["amount"]), "PDF check")
    require(not targets, "missing PDF check")
    reread = load(root, "revision_cells")
    cells = {(reread["workbook"], reread["sheet"], reread["cell"]): reread["reread"] for reread in reread}
    require(all(reread["expected"] == reread["reread"] for reread in reread), "cell reread")
    for row in load(root, "component_changes"):
        for prefix in ("a_", "b_"):
            if row[prefix + "amount"]:
                require(
                    cells[row[prefix + "workbook"], row[prefix + "sheet"], row[prefix + "cell"]] == row[prefix + "amount"],
                    "component",
                )
    opening = load(root, "opening_balances")
    for entry in opening:
        if entry["finding"] not in ("opening restatement", "no net adjustment"):
            continue
        entries = json.loads(entry["entries"])
        for currentClosing in entries:
            require(cells[entry["file"], entry["sheet"], currentClosing["cell"]] == currentClosing["amount"], "opening source")
        require(
            entry["scope"] == "consolidated"
            and entries[-1]["label"] == "restated balance"
            and entries[0]["amount"] == entry["opening"]
            and entries[-1]["amount"] == entry["restated"],
            "opening scope",
        )
        require(
            all(entry["amount"] or entry["label"] in ("add deduct", "add less", "") for entry in entries[1:-1]),
            "missing adjustment",
        )
        require(
            Decimal(entry["restated"]) - Decimal(entry["opening"])
            == Decimal(entry["adjustment"])
            == sum(Decimal(entry["amount"]) for entry in entries[1:-1] if entry["amount"]),
            "opening sum",
        )
        require(bool(Decimal(entry["adjustment"])) == (entry["finding"] == "opening restatement"), "opening status")
    return {
        "Governments": len({town for town, _ in reports}),
        "Reports": len(reports),
        "Consecutive pairs": len(pairs),
        "Account comparisons": len(rows),
        "Changed amounts": len(changed),
        **dict(sorted(states.items())),
        "Explicit comparative restatements": sum(change["restatement"] != "not established" for change in changed),
        "Separate opening restatements": sum(opening["finding"] == "opening restatement" for opening in opening),
        "Changed-case amounts located by position": sum(physical["found"] == "True" for physical in physical),
        "Additional cells checked": len(reread),
        **entryChecks.review(load, root, rows, index),
    }


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent
    for line in (folder / "SHA256SUMS.txt").read_text(encoding="utf8").splitlines():
        digest, name = line.split("  ", 1)
        require(
            Path(name).name == name and sha256((folder / name).read_bytes()).hexdigest() == digest, name
        )
    import sys

    sys.path.insert(0, str(folder))
    for key, count in verify(folder).items():
        print(key, count)
