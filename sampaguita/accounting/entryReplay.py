"""Source replay for an archive-specific review. The parser never consumes these annotations."""

import re
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook

from sampaguita.accounting.formulaEvidence import pages
from sampaguita.accounting.transferInventory import blocks, cell_state
from sampaguita.core.shared import ARCHIVE, DATA, display, read, save, sha, tabs
from sampaguita.readers.statementColumns import items, label
from verification.checks.entryChecks import calculations, key, selected, terms
from verification.checks.sourceCells import as_money


def reread(requests):
    for file, sheets in requests.items():
        for mode in (True, False):
            workbook = load_workbook(DATA / file, read_only=True, data_only=mode, keep_links=False)
            try:
                for sheet, refs in sheets.items():
                    last = max(int(re.search(r"\d+", ref["cell"])[0]) for ref in refs)
                    seen = {
                        cell.coordinate: cell.value
                        for row in workbook[sheet].iter_rows(max_row=last)
                        for cell in row
                        if cell.value is not None
                    }
                    for ref in refs:
                        cachedValue = seen.get(ref["cell"])
                        if mode:
                            value = (
                                str(display(cachedValue))
                                if isinstance(cachedValue, (int, float))
                                else ""
                                if cachedValue is None or str(cachedValue).strip() in ("", "-", "–", "—")
                                else as_money(cachedValue)
                            )
                            ref["reread"] = value
                            if value != ref["amount"]:
                                raise ValueError((file, ref, value))
                        else:
                            expr = cachedValue[1:] if isinstance(cachedValue, str) and cachedValue.startswith("=") else ""
                            ref["formula_reread"] = expr
                            if expr != ref["formula"]:
                                raise ValueError((file, ref, expr))
            finally:
                workbook.close()


def run():
    baseline = Path("reference/entryReplayOriginal.csv")
    if sha(baseline).upper() != "0C6314FB34AC7428FF046B7E0DF8E7D694F225E671A73884FF4289EDCB89F1AB":
        raise ValueError("Changed baseline")
    records = [revision for revision in read(ARCHIVE / "revisions.csv") if selected(revision)]
    if records != read(baseline):
        raise ValueError("Original cases changed. Review annotations before replay.")
    annotations = {key(annotation): annotation for annotation in read("reference/entryReview.csv")}
    sources = {
        (observation["town"], observation["year"], observation["line"], observation["period"]): observation for observation in read(ARCHIVE / "observations.csv")
    }
    inventory = read(ARCHIVE / "transfer_sheets.csv")
    sheets = defaultdict(list)
    for entry in inventory:
        if entry["sheet_state"] != "visible":
            continue
        sheets[entry["town"], entry["year"], entry["kind"], entry["section"], entry["scope"]].append(entry)
    requests = defaultdict(lambda: defaultdict(list))
    docs = defaultdict(list)
    details = defaultdict(dict)
    for entry in records:
        town, entryYear, line = key(entry)
        note = annotations.pop(key(entry))
        refs = set(note["context"].split())
        for claim in note["calculations"].split():
            refs.update(addr for _, addr, _ in terms(claim.split("=")[1]))
        for side, year, period in (("A", entry["fiscal_year"], "C"), ("B", entryYear, "B")):
            source = sources[town, year, line, period]
            docs[source["file"]].append(source)
            refs.add(side + "." + source["cell"])
            for ref in sorted(refs):
                if not ref.startswith(side):
                    continue
                prefix, cell = ref.split(".")
                kind, scope = "fs_workbook", "consolidated"
                section = "performance" if line in ("expenses", "revenue") else "position"
                if prefix.endswith("E"):
                    section = "equity"
                elif prefix.endswith("P"):
                    section = "performance"
                elif prefix.endswith("T"):
                    kind, scope, section = "annex_workbook", "trust fund", "position"
                candidates = [
                    sheet
                    for sheet in sheets[town, year, kind, section, scope]
                    if len(prefix) > 1 or sheet["sheet"] == source["sheet"]
                ]
                if len(candidates) != 1:
                    raise ValueError((key(entry), ref, "statement scope", len(candidates)))
                meta = candidates[0]
                item = {
                    "town": town,
                    "year": entryYear,
                    "line": line,
                    "ref": ref,
                    "workbook": meta["file"],
                    "sha256": meta["sha256"],
                    "sheet": meta["sheet"],
                    "scope": scope,
                    "block": meta["block"],
                    "scope_cells": meta["scope_cells"],
                    "cell": cell,
                }
                requests[meta["file"]][meta["sheet"]].append(item)
                details[key(entry)][ref] = item
        entry.update(note)
    if annotations:
        raise ValueError("Unmatched annotation")
    for sheet in tabs():
        targets = requests.get(sheet["file"], {}).get(sheet["sheet"], [])
        if not targets:
            continue
        rows = {int(sheetRow["row"]): sheetRow for sheetRow in items(sheet)}
        for ref in targets:
            column, row = re.fullmatch(r"([A-Z]+)(\d+)", ref["cell"]).groups()
            data = rows[int(row)]
            if data not in list(blocks(sheet))[int(ref["block"]) - 1]["rows"]:
                raise ValueError("Wrong fund block")
            if ref["scope"] == "consolidated" and len(ref["ref"].split(".")[0]) == 1:
                source = sources[
                    ref["town"], sheet["report_year"], ref["line"], "C" if ref["ref"][0] == "A" else "B"
                ]
                if not source["cell"].startswith(column) or re.match("[A-Z]+", source["cell"])[0] != column:
                    raise ValueError("Wrong period column")
            state, _, value, formula = cell_state(data, {column})
            ref.update(
                label=label(data),
                state=state,
                amount=str(display(value)) if value is not None else "",
                formula=formula,
            )
    reread(requests)
    texts = {}
    for file, group in docs.items():
        texts[file] = pages(file, group[0]["sha256"])
        for source in group:
            if " ".join(source["raw"].split()) not in texts[file][int(source["page"]) - 1]:
                raise ValueError((file, source["page"]))
    citations = read("reference/entryPages.csv")
    for citation in citations:
        if citation["excerpt"] not in texts[citation["file"]][int(citation["page"]) - 1]:
            raise ValueError(citation)
    save("entry_pages", citations)
    results = []
    for entry in records:
        cells = details[key(entry)]
        tests = calculations(entry, cells)
        if any(test[-1] for test in tests):
            print("Nonzero candidate residual", key(entry), tests)
        results.append(
            {
                field: entry[field]
                for field in (
                    "town",
                    "year",
                    "line",
                    "finding",
                    "level",
                    "observed",
                    "interpretation",
                    "a",
                    "b",
                    "revision",
                    "base_change",
                    "a_gap",
                    "b_gap",
                    "a_pdf",
                    "a_page",
                    "b_pdf",
                    "b_page",
                    "calculations",
                    "context",
                )
            }
            | {
                "cause": "not established",
                "test_residuals": " | ".join(str(test[-1]) for test in tests),
                "a_workbook": cells["A." + entry["a_cell"]]["workbook"],
                "a_sheet": cells["A." + entry["a_cell"]]["sheet"],
                "a_cell": entry["a_cell"],
                "b_workbook": cells["B." + entry["b_cell"]]["workbook"],
                "b_sheet": cells["B." + entry["b_cell"]]["sheet"],
                "b_cell": entry["b_cell"],
            }
        )
    save("entry_review", results)
    save("entry_cells", [detail for group in details.values() for detail in group.values()])
    print(
        "Source reviews",
        len(docs),
        "PDFs",
        len(requests),
        "workbooks",
        Counter((result["finding"], result["level"]) for result in results),
    )
