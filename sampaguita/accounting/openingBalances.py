"""Separate January opening adjustments, explicit year labels and component locators."""

import json
import re
from collections import Counter, defaultdict
from decimal import Decimal

from sampaguita.accounting.transferInventory import cell_state, year_columns
from sampaguita.core.shared import ARCHIVE, display, read, save, scaled, tabs
from sampaguita.readers.statementColumns import heading, items, label


def detail(row, columns):
    state, cell, value, formula = cell_state(row, columns)
    return {
        "label": label(row) if row else "",
        "state": state,
        "cell": cell,
        "amount": str(display(value)) if value is not None else "",
        "formula": formula,
    }


def opening(sheet, meta):
    rows = items(sheet)
    year = sheet["report_year"]
    cols, axis = year_columns(sheet, int(year))
    first = [
        rowPosition
        for rowPosition, row in enumerate(rows)
        if re.match(
            r"(?:balance (?:at |as (?:at|of) )?(?:january 1\b|beginning)|beginning balance)", label(row)
        )
    ]
    last = [rowPosition for rowPosition, row in enumerate(rows) if label(row) == "restated balance"]
    out = {field: meta[field] for field in ("town", "year", "file", "sha256", "sheet", "scope", "scope_cells")} | {
        "axis": axis,
        "opening": "",
        "restated": "",
        "adjustment": "",
        "residual": "",
        "entries": "",
    }
    if not first or not last:
        return out | {"finding": "missing row"}
    if len(first) != 1 or len(last) != 1 or first[0] >= last[0]:
        return out | {"finding": "ambiguous section"}
    entries = [detail(row, cols) for row in rows[first[0] : last[0] + 1]]
    start, end = entries[0], entries[-1]
    out.update(
        opening=start["amount"],
        restated=end["amount"],
        entries=json.dumps(entries, separators=(",", ":")),
    )
    parts = [
        entry
        for entry in entries[1:-1]
        if not (
            entry["label"] in ("add deduct", "add less", "")
            and entry["state"] in ("blank cell", "explicit zero")
        )
    ]
    if meta["scope"] != "consolidated" or not meta["scope_cells"]:
        state = "insufficient scope"
    elif any(labelYear != year for labelYear in re.findall(r"\b20\d\d\b", start["label"])):
        state = "opening date conflict"
    elif scaled(heading(sheet)) or len(cols) != 1 or not re.search(r"[A-Z]+\d+", axis):
        state = "unresolved axis or units"
    elif not parts or any(
        not re.match(r"prior (?:period|year)|changes? in accounting policy", part["label"]) for part in parts
    ):
        state = "review components"
    elif any(entry["amount"] == "" or "[" in entry["formula"] for entry in [start, *parts, end]):
        state = "incomplete components"
    else:
        out["adjustment"] = sum(Decimal(part["amount"]) for part in parts)
        out["residual"] = Decimal(end["amount"]) - Decimal(start["amount"]) - out["adjustment"]
        state = (
            "conflicting figures"
            if out["residual"]
            else "opening restatement"
            if out["adjustment"]
            else "no net adjustment"
        )
    return out | {"finding": state}


def components(sheet, source):
    line = source["line"]
    column, stop = re.fullmatch(r"([A-Z]+)(\d+)", source["cell"]).groups()
    stop = int(stop)
    anchor = re.search(r"[A-Z]+(\d+)", source["axis"])
    if not anchor or line == "equity":
        return {}
    rows = [sheetRow for sheetRow in items(sheet) if int(anchor[1]) < int(sheetRow["row"]) < stop]
    if line in ("liabilities", "expenses"):
        marker = "total assets" if line == "liabilities" else "total revenue"
        separatorPositions = [rowPosition for rowPosition, row in enumerate(rows) if label(row).startswith(marker)]
        if len(separatorPositions) != 1:
            return {}
        rows = rows[separatorPositions[0] + 1 :]
    seen = Counter()
    parts = {}
    for row in rows:
        name = label(row)
        if not name or name.startswith(("total ", "subtotal ")):
            continue
        seen[name] += 1
        parts[name, seen[name]] = detail(row, {column})
    return parts


def run(sources, revisions):
    inventory = defaultdict(list)
    for transferSheet in read(ARCHIVE / "transfer_sheets.csv"):
        inventory[transferSheet["file"], transferSheet["sheet"]].append(transferSheet)
    sourceIndex = {(source["town"], int(source["year"]), source["line"], source["period"]): source for source in sources}
    needed = defaultdict(list)
    pairs = []
    for revision in revisions:
        if revision["base_change"]:
            town, year, line = revision["town"], int(revision["year"]), revision["line"]
            pair = [sourceIndex[town, year - 1, line, "C"], sourceIndex[town, year, line, "B"]]
            pairs.append(pair)
            for transferSheet in pair:
                needed[transferSheet["workbook"], transferSheet["sheet"]].append(transferSheet)
    balances = []
    marks = []
    parts = {}
    for sheet in tabs():
        key = sheet["file"], sheet["sheet"]
        for revision in sheet["rows"]:
            for cell in revision["cells"]:
                if cell["type"] == "n":
                    continue
                value = " ".join((cell["value"] or "").split())
                if re.search(r"(?i)\brestated\b", value) and value.lower() != "restated balance":
                    marks.append(
                        {
                            field: sheet[field]
                            for field in ("town", "report_year", "file", "kind", "sha256", "sheet", "state")
                        }
                        | {"cell": cell["address"], "label": value, "hidden": revision["hidden"]}
                    )
        if sheet["kind"] != "fs_workbook" or sheet["state"] != "visible":
            continue
        meta = inventory[key]
        if len(meta) == 1 and meta[0]["section"] == "equity":
            entry = opening(sheet, meta[0])
            town, year = entry["town"], int(entry["year"])
            entry["original_equity"] = sourceIndex.get((town, year - 1, "equity", "C"), {}).get("amount", "")
            entry["comparative_equity"] = sourceIndex.get((town, year, "equity", "B"), {}).get("amount", "")
            balances.append(entry)
        for transferSheet in needed[key]:
            parts[transferSheet["file"], transferSheet["line"], transferSheet["period"]] = components(sheet, transferSheet)
    trace = []
    for firstObservation, secondObservation in pairs:
        left, right = [parts[observation["file"], observation["line"], observation["period"]] for observation in (firstObservation, secondObservation)]
        for name, position in sorted(set(left) | set(right)):
            old = left.get((name, position), detail(None, set()))
            new = right.get((name, position), detail(None, set()))
            if old["amount"] == new["amount"]:
                continue
            trace.append(
                {field: secondObservation[field] for field in ("town", "year", "line")}
                | {"label": name, "occurrence": position}
                | {
                    prefix + field: value
                    for prefix, observation, snapshot in (("a_", firstObservation, old), ("b_", secondObservation, new))
                    for field, value in (
                        {"workbook": observation["workbook"], "sheet": observation["sheet"]} | snapshot
                    ).items()
                    if field != "label"
                }
                | {
                    "change": Decimal(new["amount"]) - Decimal(old["amount"])
                    if old["amount"] and new["amount"]
                    else ""
                }
            )
    save("opening_balances", balances)
    save("restatement_labels", marks, ("file", "sheet", "cell", "label"))
    save("component_changes", trace, ("town", "year", "line", "label"))
    print("Opening balances", Counter(balance["finding"] for balance in balances))
