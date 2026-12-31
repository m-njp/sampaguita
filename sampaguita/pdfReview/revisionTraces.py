"""Follow checked amounts across adjacent reports using exact peso arithmetic."""

from collections import defaultdict
from decimal import Decimal

POSITION = ("assets", "liabilities", "equity")
OPERATIONS = ("revenue", "expenses")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def index(rows):
    tables = defaultdict(dict)
    for row in rows:
        group = tables[row["town"], int(row["year"])]
        require(row["line"] not in group, "duplicate summary line")
        group[row["line"]] = row
    return dict(tables)


def position(amounts):
    if all(name in amounts for name in POSITION):
        return amounts["assets"] - amounts["liabilities"] - amounts["equity"]
    return None


def values(table, side):
    return {name: Decimal(row[side]) for name, row in table.items() if row[side]}


def relationships(original, reprint, delta):
    start = position(original)
    end = position(reprint)
    changed = [name for name in POSITION if delta.get(name)]
    links = defaultdict(list)

    def attach(names, note):
        for name in names:
            if delta.get(name):
                links[name].append(note)

    if None not in (start, end):
        if start and not end:
            attach(changed, "balance restored")
        if not start and end:
            attach(changed, "imbalance introduced")
        if len(changed) == 2 and start == end:
            attach(changed, "position offset")
    if all(name in delta for name in OPERATIONS):
        net = delta["revenue"] - delta["expenses"]
        if not net and delta["revenue"]:
            attach(OPERATIONS, "net unchanged")
        if net and net == delta.get("equity"):
            attach((*OPERATIONS, "equity"), "equity change equals change in implied net")
    return links


def trace(tables, cases, nets):
    checks = {(row["town"], int(row["year"]), row["side"]): row for row in nets}
    latest = {}
    for town, year in tables:
        latest[town] = max(latest.get(town, year), year)
    for case in cases:
        if str(case["revision"]) != "1":
            continue
        town = case["town"]
        year = int(case["year"])
        require(
            (town, year - 1) in tables and (town, year) in tables, f"Missing report for {town} {year}"
        )
        earlier = tables[town, year - 1]
        later = tables[town, year]
        original = values(earlier, "current")
        reprint = values(later, "prior")
        delta = {name: reprint[name] - value for name, value in original.items() if name in reprint}
        require(any(delta.values()), f"Unsubstantiated revision for {town} {year}")
        links = relationships(original, reprint, delta)
        for line, change in delta.items():
            if not change:
                continue
            old, new = earlier[line], later[line]
            notes = links[line]
            require(
                old["year"] == str(year - 1) and old["file"] == new["previous_file"],
                "broken predecessor",
            )
            require(Decimal(new["revision"]) == change, "changed line disagrees with ledger")
            anchor = tables.get((town, year - 2), {}).get(line, {})
            anchorSource = ""
            if (
                anchor.get("current")
                and old["prior"]
                and Decimal(anchor["current"]) == reprint[line] == Decimal(old["prior"])
            ):
                notes.append("matches two-year-old original")
                anchorSource = f"{anchor['file']} p. {anchor['page']}"
            if old["computed"] and Decimal(old["prior"]) + Decimal(old["change"]) == reprint[line]:
                notes.append("earlier change reconciles")
            if original[line] == 0:
                notes.append("original explicitly zero")
            if (
                line == "equity"
                and original[line] == original.get("assets")
                and original.get("liabilities")
            ):
                notes.append("original equity duplicates assets")
            net = checks.get((town, year, "prior")) if line in OPERATIONS else None
            if net and Decimal(net["residual"]):
                notes.append("comparative net conflict")
            yield {
                "id": f"{town} {year} {line}",
                "town": town,
                "year": year,
                "fiscal_year": year - 1,
                "line": line,
                "original": original[line],
                "reprint": reprint[line],
                "delta": change,
                "original_file": old["file"],
                "original_page": old["page"],
                "original_header": old["header"],
                "original_row": old["raw"],
                "later_file": new["file"],
                "later_page": new["page"],
                "later_header": new["header"],
                "later_row": new["raw"],
                "original_check": old["status"],
                "later_check": new["status"],
                "older_source": anchorSource,
                "balance_before": position(original),
                "balance_after": position(reprint),
                "net_gap": net["residual"] if net else "",
                "net_page": net["page"] if net else "",
                "checks": " | ".join(notes),
                "searched_through": latest[town],
            }


def compare(rows, other, visual):
    alternate = {(row["town"], int(row["year"]), row["line"]): row for row in other}
    checked = {(row["town"], int(row["year"]), row["line"], row["field"]): row for row in visual}
    for row in rows:
        for field, year, key, page in (
            ("current", row["fiscal_year"], "original", "original_page"),
            ("prior", row["year"], "reprint", "later_page"),
        ):
            rowKey = row["town"], year, row["line"]
            source = alternate.get(rowKey, {})
            value = source.get(field)
            method = "second reader"
            if not value:
                source = checked.get((*rowKey, field), {})
                method = "visual"
                value = source.get("amount")
            outcome = (
                "held"
                if not value
                else "match"
                if Decimal(value) == row[key] and source["page"] == row[page]
                else "different"
            )
            yield {
                "id": row["id"],
                "side": field,
                "year": year,
                "method": method,
                "expected": value,
                "expected_page": source.get("page", ""),
                "amount": row[key],
                "page": row[page],
                "outcome": outcome,
            }


def interpret(rows, reviews):
    byId = {row["id"]: row for row in rows}
    require(len(byId) == len(rows), "duplicate trace")
    for row in rows:
        row.update(cause="unresolved", lead="", citation="")
        if "matches two-year-old original" in row["checks"]:
            row.update(
                cause="inferred",
                lead="Possible reuse of an older comparative.",
                citation=row["older_source"],
            )
        if "original equity duplicates assets" in row["checks"] and "balance restored" in row["checks"]:
            row.update(
                cause="inferred",
                lead="Possible duplication of the asset figure in the equity row.",
                citation=f"{row['original_file']} p. {row['original_page']}",
            )
    for note in reviews:
        if not note["affected_ids"]:
            continue
        for key in note["affected_ids"].split(" | "):
            row = byId[key]
            require(
                row["town"] == note["town"] and int(note["publication"]) == row["fiscal_year"],
                "unrelated narrative",
            )
            require(
                note["decision"] == "amount match"
                and abs(row["delta"]) == Decimal(note["anchor"].replace(",", "")),
                "unverified match",
            )
            row.update(
                cause="inferred", lead=note["why"], citation=f"{note['file']} p. {note['from_page']}"
            )
