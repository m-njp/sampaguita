"""Training and evaluation rows for the 2.5P classifier (core environment)."""

import json
from pathlib import Path

from sampaguita.model.faceStatementOntology import NONE
from sampaguita.model.rowPrompts import prompt
from sampaguita.model.trainingLabels import allowed, label_book, usable
from sampaguita.structure.workbookPanels import group, pool_books, structure

ROWS = Path("artifacts/model/rows.jsonl")
FOLDS = Path("artifacts/model/folds.json")


def rows_of(workbook, blocks, year, fold=None):
    labels = label_book(blocks, (year, year - 1))
    out = []
    for block in usable(blocks):
        for row in block["rows"]:
            if not any(amount["cells"] for amount in row["amounts"].values()):
                continue
            label = labels.get(row["id"]) or {}
            out.append(
                dict(
                    id=row["id"],
                    book=workbook["book_sha"],
                    sheet=block["sheet"],
                    row=row["row"],
                    role=block["role"],
                    group=group(workbook),
                    pool="cagayan" if workbook["province"] == "Cagayan" else "development",
                    fold=fold,
                    key=row.get("key"),
                    caption=row["caption"],
                    section=row["section"],
                    subsection=row["subsection"],
                    allowed=allowed(block, row) + [NONE],
                    label=label.get("label"),
                    votes=label.get("votes"),
                    prompt=prompt(block, row),
                )
            )
    return out


def build(outPath=ROWS):
    folds = json.loads(FOLDS.read_text(encoding="utf8"))
    out = []
    for workbook, sheets, year in pool_books():
        blocks, _ = structure(workbook, sheets, year)
        out += rows_of(workbook, blocks, year, folds[group(workbook)])
    outPath = Path(outPath)
    outPath.parent.mkdir(parents=True, exist_ok=True)
    with open(outPath, "w", encoding="utf8", newline="\n") as outputStream:
        for row in out:
            outputStream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return out


def read(path=ROWS):
    with open(path, encoding="utf8") as fileStream:
        return [json.loads(line) for line in fileStream]
