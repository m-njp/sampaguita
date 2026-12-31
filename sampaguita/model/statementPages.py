"""Whole statements as pages for the statement reader: every printed line in order, never a peso amount."""

import json

from sampaguita.model.pageFiles import PAGES
from sampaguita.model.rowPrompts import level
from sampaguita.model.trainingLabels import usable

WIDTH = 90


def _caption(row):
    text = " ".join((row.get("scrubbed") or row["caption"] or "").split()) or "(no caption)"
    return text if len(text) <= WIDTH else text[: WIDTH - 3] + "..."


def page(block, known, **about):
    """One statement; known maps a row id to its training row, and rows without an amount are headings."""
    lines = []
    for row in block["rows"]:
        hasAmount = any(amount["cells"] for amount in row["amounts"].values())
        if not hasAmount and not row["caption"]:
            continue
        source = known.get(row["id"], {})
        lines.append(
            dict(
                id=row["id"],
                caption=_caption(row),
                amount=hasAmount,
                level=level(block, row) if hasAmount else "heading",
                section=row["section"] or None,
                allowed=source.get("allowed"),
                label=source.get("label"),
            )
        )
    return dict(id=block["id"], role=block["role"], lines=lines, **about)


def pages_of(blocks, rows):
    """Pages for the usable statements of one workbook, with the group and fold of its rows."""
    known = {row["id"]: row for row in rows}
    out = []
    for block in usable(blocks):
        mine = [known[row["id"]] for row in block["rows"] if row["id"] in known]
        if mine:
            out.append(page(block, known, group=mine[0]["group"], fold=mine[0]["fold"]))
    return out


def build(outPath=PAGES):
    from sampaguita.model.trainingRows import read
    from sampaguita.structure.workbookPanels import pool_books, structure

    rows = read()
    out = []
    for workbook, sheets, year in pool_books():
        blocks, _ = structure(workbook, sheets, year)
        out += pages_of(blocks, rows)
    outPath.parent.mkdir(parents=True, exist_ok=True)
    with open(outPath, "w", encoding="utf8", newline="\n") as stream:
        for item in out:
            stream.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
    return out
