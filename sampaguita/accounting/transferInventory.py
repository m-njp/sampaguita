"""Statement and schedule inventory. Never pool funds, locations or statement roles."""

import json
import re
from collections import defaultdict
from itertools import pairwise

from sampaguita.core.shared import CACHE, display, number, save, tabs
from sampaguita.readers.statementColumns import column_of, items, label, norm, resolve, role, text

TERMS = re.compile(
    r"\b(?:transf\w*|subsid\w*|assistance|donations?|grants?|inter ?fund|inter local|due (?:from|to) (?:other funds|ngas|lgus|goccs|ngos|local government units)|funds? (?:received|released)|remittances?)\b"
)
FUNDS = re.compile(
    r"\b(?:general fund|special education fund|trust funds?|economic enterprise(?:s| fund)?|special accounts?|sef|gf|f\d{3})\b"
)
CLOSE = re.compile(r"(?:surplus(?: deficit)?|deficit) for the (?:period|year)|net income(?: loss)?")


def direction(label):
    if "income before" in label or label.startswith("before "):
        return "subtotal"
    if label.startswith("due "):
        return "agency balance"
    if "transfer" not in label and "subsid" not in label and "assistance" not in label:
        return "related"
    if label.startswith("net "):
        return "net"
    if re.search(r"\bfrom\b", label) and not re.search(r"\bto\b", label):
        return "in"
    if re.search(r"\bto\b", label) and not re.search(r"\bfrom\b", label):
        return "out"
    if re.fullmatch(r"(?:add deduct )?transfers? (?:assistance and )?(?:and )?subsid(?:y|ies)", label):
        return "net"
    return "unspecified"


def context(sheet):
    top = []
    for row in items(sheet)[:12]:
        if re.match(
            r"^(?:tax revenue|assets|revenue|cash flows from|balance at|income before)", label(row)
        ):
            break
        top.extend(
            cell for cell in row["cells"] if cell["type"] in ("s", "str", "inlineStr") and text(cell)
        )
    heading = norm(" ".join(map(text, top)))
    segment = next(
        (
            name
            for name, pattern in (
                ("equity", r"changes in (?:net assets|equity)"),
                ("cash", r"cash flows?"),
                ("budget", r"comparison of budget|budget and actual"),
                (
                    "performance",
                    r"statements? (?:of )?(?:financial )?performance|income (?:and )?expenses",
                ),
                ("position", r"financial position|balance sheets?"),
                ("PPE", r"property plant|ppe\b|fixed assets"),
                ("transfer schedule", r"transfer|subsid"),
                ("budget", r"budget|appropriations?"),
            )
            if re.search(pattern, heading)
        ),
        "other",
    )
    funds = set(FUNDS.findall(heading))
    consolidated = bool(re.search(r"\b(?:consolidated|all funds)\b", heading))
    scope = (
        "multiple scopes"
        if len(funds) > 1 or (consolidated and funds)
        else "consolidated"
        if consolidated
        else next(iter(funds), "unresolved")
    )
    marks = [
        cell["address"] + "=" + text(cell)[:100]
        for cell in top
        if re.search(r"fund|consolidated|statement|schedule|enterprise|^f\d{3}$", norm(text(cell)))
    ]
    return segment, scope, " | ".join(marks[:8])


def year_columns(sheet, year):
    cols, axis = resolve(sheet, year)
    if len(cols) > 1:
        occupied = {
            column_of(cell)
            for row in items(sheet)
            if label(row)
            for cell in row["cells"]
            if column_of(cell) in cols and number(cell) is not None and text(cell) != str(year)
        }
        if len(occupied) == 1:
            return occupied, axis + " merged " + next(iter(occupied))
    return cols, axis


def cell_state(row, columns):
    if row is None:
        return "missing row", "", None, ""
    if len(columns) != 1:
        return "unresolved column", "", None, ""
    address = next(iter(columns)) + str(row["row"])
    cell = next((cell for cell in row["cells"] if cell["address"] == address), None)
    if not cell:
        return "blank cell", address, None, ""
    amount = number(cell)
    if amount is None:
        status = (
            "uncached formula"
            if "formula" in cell and not text(cell)
            else "blank cell"
            if not text(cell)
            else "dash"
            if text(cell) in ("-", "–", "—")
            else "unreadable"
        )
    else:
        status = "explicit zero" if amount == 0 else "amount"
    return status, address, amount, cell.get("formula") or ""


def blocks(sheet):
    starts = [
        rowPosition
        for rowPosition, row in enumerate(sheet["rows"])
        if row["hidden"] == "0"
        and re.search(
            r"\b(?:statements? (?:of )?(?:financial|changes|cash|income|condensed|performance|comparison)|schedule of property plant)\b",
            label(row),
        )
    ]
    cuts = [0, *starts[1:], len(sheet["rows"])]
    for start, stop in pairwise(cuts):
        yield sheet | {"rows": sheet["rows"][start:stop]}


def ledger():
    inventory = []
    entries = []
    anchors = defaultdict(list)
    links = defaultdict(list)
    for original in tabs():
        for blockId, sheet in enumerate(blocks(original), 1):
            section, scope, scopeCells = context(sheet)
            report = sheet["town"], sheet["report_year"]
            formal = sheet["kind"] == "fs_workbook" and sheet["state"] == "visible"
            if formal and section == "performance" and role(sheet) == "performance":
                anchors[report].append((sheet, scope, scopeCells))
            if (
                formal
                and scope == "consolidated"
                and section in ("position", "performance", "cash", "equity", "PPE")
            ):
                links[report, section].append(sheet["file"] + "#" + sheet["sheet"])
            meta = {
                "town": report[0],
                "year": report[1],
                "file": sheet["file"],
                "sheet": sheet["sheet"],
                "kind": sheet["kind"],
                "section": section,
                "scope": scope,
                "block": blockId,
            }
            axes = [
                (period, *year_columns(sheet, int(report[1]) - offset))
                for offset, period in enumerate(("C", "B"))
            ]
            hits = 0
            movement = set()
            active = scope
            origin = scopeCells
            for row in sheet["rows"]:
                name = label(row)
                if FUNDS.fullmatch(name) and len(row["cells"]) == 1:
                    active = name
                    origin = row["cells"][0]["address"] + "=" + text(row["cells"][0])
                local = meta | {"scope": active, "scope_ref": origin}

                sources = [
                    cell
                    for cell in row["cells"]
                    if cell["type"] in ("s", "str", "inlineStr") and TERMS.search(norm(text(cell)))
                ]
                if section == "PPE":
                    for source in sources:
                        if re.fullmatch(r"transfers?(?: adj(?:ustments?)?)?", norm(text(source))):
                            movement.add(column_of(source))
                    for source in row["cells"]:
                        if column_of(source) in movement and number(source) is not None:
                            entries.append(
                                local
                                | {
                                    "label_cell": source["address"],
                                    "caption": "PPE movement column",
                                    "direction": "unclassified movement",
                                    "period": "",
                                    "axis": "",
                                    "state": "explicit zero" if number(source) == 0 else "undated amount",
                                    "cell": source["address"],
                                    "amount": display(number(source)),
                                    "formula": source.get("formula") or "",
                                    "raw_cells": "",
                                    "visibility": row["hidden"],
                                }
                            )
                            hits += 1
                for source in sources:
                    caption = text(source)
                    if len(caption) > 180:
                        continue
                    hits += 1
                    detail = local | {
                        "label_cell": source["address"],
                        "caption": caption,
                        "direction": direction(norm(caption)),
                        "visibility": row["hidden"],
                    }
                    for period, cols, axis in axes:
                        state, addr, value, formula = cell_state(row, cols)
                        raw = ""
                        if not addr:
                            raw = " | ".join(
                                cell["address"]
                                + "="
                                + text(cell)
                                + (" [" + cell["formula"] + "]" if cell.get("formula") else "")
                                for cell in row["cells"]
                                if number(cell) is not None or cell.get("formula")
                            )
                        entries.append(
                            detail
                            | {
                                "period": period,
                                "axis": axis,
                                "state": state,
                                "cell": addr,
                                "amount": display(value) if value is not None else "",
                                "formula": formula,
                                "raw_cells": raw,
                            }
                        )
            inventory.append(
                meta
                | {
                    "sha256": sheet["sha256"],
                    "sheet_state": sheet["state"],
                    "scope_cells": scopeCells,
                    "mentions": hits,
                }
            )
    for transfer in inventory:
        transfer["related_statement"] = (
            " | ".join(links[(transfer["town"], transfer["year"]), transfer["section"]]) if transfer["kind"] != "fs_workbook" else ""
        )
    save("transfer_sheets", inventory)
    save("transfer_rows", entries)
    return anchors


def pdf_schedules():
    rows = []
    with (CACHE / "pages.jsonl").open(encoding="utf8") as pageStream:
        for raw in pageStream:
            page = json.loads(raw)
            lines = [" ".join(line.split()) for line in page["text"].splitlines() if line.strip()]
            header = ""
            for linePosition, line in enumerate(lines):
                if len(line) < 100 and re.search(r"\b20\d\d\s+(?:CY\s+)?20\d\d\b", line):
                    header = line
                if not re.match(
                    r"(?i)^(?:comparative statements? of )?funds? (?:transferred to|received from)\b", line
                ):
                    continue
                block = []
                for followingLine in lines[linePosition + 1 : linePosition + 15]:
                    if (
                        re.match(r"(?i)^(?:funds? |appropriat|independent |audit |[ivx]+\. )", followingLine)
                        or len(followingLine) > 130
                    ):
                        break
                    if re.match(
                        r"(?i)^(?:due |others?|total|ngas?|lgus?|ngos?|goccs?|pos?\b|national |local |[\d₱(])",
                        followingLine,
                    ):
                        block.append(followingLine)
                    if re.match("(?i)^total", followingLine):
                        break
                rows.append(
                    {field: page[field] for field in ("town", "year", "file", "sha256", "page")}
                    | {
                        "source_line": linePosition + 1,
                        "heading": line,
                        "nearby_header": header,
                        "detail": " | ".join(block),
                        "basis": "due accounts"
                        if any(line.lower().startswith("due ") for line in block)
                        else "unconfirmed",
                    }
                )
    save("agency_tables", rows)
