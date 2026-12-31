"""Held-out challenge rows for gates G5 to G7, as context prompts (core environment)."""

import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from sampaguita.model.classNames import EXPANDED, NONE
from sampaguita.model.rowPrompts import mask_statement_and_section, prompt
from sampaguita.model.trainingLabels import allowed, usable
from sampaguita.structure.workbookPanels import cagayan_books, development_books, group, load, structure

MODEL = Path("artifacts/model")
OUT = MODEL / "challenges"
FOLDS = MODEL / "folds.json"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
FLIP = {"to": "from", "from": "to", "inflow": "outflow", "outflow": "inflow"}
OPPOSITE = {
    side: other
    for firstWord, secondWord in (
        ("due_from_funds", "due_to_funds"),
        ("transfer_in", "transfer_out"),
        ("subsidy_in", "subsidy_out"),
        ("cash_inflow", "cash_outflow"),
    )
    for side, other in ((firstWord, secondWord), (secondWord, firstWord))
}


def flip(text):
    return re.sub(
        r"\b(from|to)\b|inflow|outflow", lambda wordMatch: FLIP[wordMatch[0].lower()], text, count=1, flags=re.I
    )


def expected(cls):
    return cls if cls in EXPANDED else NONE


@dataclass(eq=False)
class Books:
    meta: dict
    cache: dict = field(default_factory=dict)

    @classmethod
    def load(cls):
        """Every Cagayan and development workbook by hash, with statement blocks built on first use."""
        meta = {workbook["book_sha"]: (workbook, sheets, workbook["report_year"]) for workbook, sheets in cagayan_books()}
        for workbook, sheets, _ in development_books().values():
            meta[workbook["book_sha"]] = (workbook, sheets, 2024)
        return cls(meta)

    def blocks(self, sha):
        if sha not in self.cache:
            workbook, sheets, year = self.meta[sha]
            self.cache[sha] = structure(workbook, sheets, year)[0]
        return self.cache[sha]

    def find(self, sha, sheet, rownum):
        for block in usable(self.blocks(sha)):
            if block["sheet"] == sheet:
                for row in block["rows"]:
                    if row["row"] == rownum and any(amount["cells"] for amount in row["amounts"].values()):
                        return block, row
        return None


def placed(books, folds, sha, block, row, text, tagNeighbors=True, **extra):
    from sampaguita.core.entityScrub import scrub

    workbook, _, year = books.meta[sha]
    scrubbedText = scrub(text, workbook["town"], workbook["province"], year)
    row = dict(row, scrubbed=scrubbedText, caption=text)
    rows = [row if blockRow["id"] == row["id"] else blockRow for blockRow in block["rows"]]
    return dict(
        group=group(workbook),
        fold=folds[group(workbook)],
        role=block["role"],
        allowed=allowed(block, row) + [NONE],
        prompt=prompt(dict(block, rows=rows), row, tagNeighbors=tagNeighbors),
        label=None,
        host=row["id"],
        **extra,
    )


def perturb(books, folds):
    with open("results/pageTriage/workbook_review.csv", encoding="utf-8-sig", newline="") as reviewStream:
        review = {row["id"]: row for row in csv.DictReader(reviewStream)}
    out = []
    for challenge in load("results/cagayanProofs/challenge.json"):
        reviewRow = review.get(challenge["id"])
        if not reviewRow or reviewRow["sha256"] not in books.meta:
            continue
        hit = books.find(reviewRow["sha256"], reviewRow["sheet"], int(reviewRow["cell"].lstrip(LETTERS)))
        if not hit:
            continue
        variants = dict(challenge["variants"])
        if challenge["truth"] in OPPOSITE and flip(variants["clean"]) != variants["clean"]:
            variants["flip"] = flip(variants["clean"])
        for variant, text in sorted(variants.items()):
            want = expected(OPPOSITE.get(challenge["truth"])) if variant == "flip" else expected(challenge["truth"])
            out.append(
                placed(
                    books,
                    folds,
                    reviewRow["sha256"],
                    *hit,
                    text,
                    id=f"{challenge['id']}|{variant}",
                    case=challenge["id"],
                    variant=variant,
                    expect=want,
                )
            )
    return out


def out_of_distribution_rows(books, folds, rows):
    hosts = sorted(
        (row for row in rows if row["label"]),
        key=lambda row: hashlib.sha256(("qwen-ood|" + row["id"]).encode()).hexdigest(),
    )
    out = []
    with open("results/pageTriage/ood.jsonl", encoding="utf8") as noiseStream:
        items = [json.loads(line) for line in noiseStream]
    for position, item in enumerate(items):
        host = hosts[position]
        block, row = books.find(host["book"], host["sheet"], host["row"])
        out.append(
            placed(
                books,
                folds,
                host["book"],
                block,
                row,
                item["text"],
                id=f"ood|{item['id']}",
                expect=None,
                old=dict(decision=item.get("decision"), set=item.get("set")),
            )
        )
    return out


def unseen(books, folds):
    out = []
    with open("results/pageTriage/unseen.jsonl", encoding="utf8") as unseenStream:
        for line in unseenStream:
            unseenRow = json.loads(line)
            if not unseenRow.get("sha256") or not unseenRow.get("cell") or unseenRow["sha256"] not in books.meta:
                continue
            hit = books.find(unseenRow["sha256"], unseenRow["sheet"], int(unseenRow["cell"].lstrip(LETTERS)))
            if not hit:
                continue
            out.append(
                placed(
                    books,
                    folds,
                    unseenRow["sha256"],
                    *hit,
                    unseenRow["text"],
                    id=f"unseen|{unseenRow['id']}",
                    kind=unseenRow["kind"],
                    expect=expected(unseenRow["truth"]),
                    old=unseenRow.get("prediction"),
                )
            )
    return out


def _split_block_row(block, row, text, mode):
    words = " ".join(text.split()).split()
    if len(words) < 2:
        return None
    splitAt = len(words) - 1 if len(words) <= 3 else len(words) // 2
    head, tail = " ".join(words[:splitAt]), " ".join(words[splitAt:])
    emptyAmounts = {yearAxis: dict(cells=[]) for yearAxis in block["axes"]}
    textOnly = dict(
        id=f"{row['id']}|split_{mode}",
        row=row["row"],
        caption=head if mode == "forward" else tail,
        scrubbed=head if mode == "forward" else tail,
        section=row["section"],
        subsection=row["subsection"],
        combined=False,
        amounts=emptyAmounts,
        levels={},
    )
    main = dict(
        row,
        caption=tail if mode == "forward" else head,
        scrubbed=tail if mode == "forward" else head,
    )
    newRows = []
    for blockRow in block["rows"]:
        if blockRow["id"] == row["id"]:
            if mode == "forward":
                newRows.extend([textOnly, main])
            else:
                newRows.extend([main, textOnly])
        else:
            newRows.append(blockRow)
    return dict(block, rows=newRows), main


def split_adversarial(books, folds, tagNeighbors=True):
    from sampaguita.core.entityScrub import scrub

    with open("results/pageTriage/workbook_review.csv", encoding="utf-8-sig", newline="") as reviewStream:
        review = {row["id"]: row for row in csv.DictReader(reviewStream)}
    out = []
    for position, challenge in enumerate(load("results/cagayanProofs/challenge.json")):
        reviewRow = review.get(challenge["id"])
        if not reviewRow or reviewRow["sha256"] not in books.meta:
            continue
        hit = books.find(reviewRow["sha256"], reviewRow["sheet"], int(reviewRow["cell"].lstrip(LETTERS)))
        if not hit:
            continue
        workbook, _, year = books.meta[reviewRow["sha256"]]
        block, row = hit
        clean = scrub(challenge["variants"]["clean"], workbook["town"], workbook["province"], year)
        typo = scrub(challenge["variants"].get("typo", clean), workbook["town"], workbook["province"], year)
        want = expected(challenge["truth"])
        specs = (
            ("forward_split", clean, "forward"),
            ("trailing_split", clean, "trailing"),
            (
                "split_typo",
                typo if len(typo.split()) >= 2 else clean,
                "forward" if position % 2 == 0 else "trailing",
            ),
        )
        for variant, text, mode in specs:
            built = _split_block_row(block, row, text, mode)
            if not built:
                continue
            splitBlock, main = built
            out.append(
                dict(
                    id=f"{challenge['id']}|{variant}",
                    case=challenge["id"],
                    variant=variant,
                    expect=want,
                    group=group(workbook),
                    fold=folds[group(workbook)],
                    role=splitBlock["role"],
                    allowed=allowed(splitBlock, main) + [NONE],
                    prompt=prompt(splitBlock, main, tagNeighbors=tagNeighbors),
                    label=None,
                    host=row["id"],
                )
            )
    return out


def title_rescue(books, folds):
    from sampaguita.structure.statementCascade import analyse

    out = []
    for workbook, sheets, _ in development_books().values():
        blks = books.blocks(workbook["book_sha"])
        groupName = group(workbook)
        fold = folds[groupName]
        for block in usable(blks):
            if block["role"] not in ("position", "performance"):
                continue
            sheetId = f"dev|{workbook['book_sha'][:12]}|{block['sheet']}"
            dataRows = [row for row in block["rows"] if any(amount["cells"] for amount in row["amounts"].values())]
            for dataRow in dataRows:
                out.append(
                    dict(
                        id=f"rescue|{sheetId}|{dataRow['row']}",
                        sheet_id=sheetId,
                        source="development",
                        expect_role=block["role"],
                        n_data=len(dataRows),
                        group=groupName,
                        fold=fold,
                        role="other",
                        allowed=list(EXPANDED) + [NONE],
                        prompt=mask_statement_and_section(prompt(block, dataRow)),
                        label=None,
                        section=dataRow["section"],
                    )
                )
    for sheetRecord in load("results/cagayanProofs/ood_sheets.json"):
        baseRows = sheetRecord["rows"]
        header = dict(
            row="1",
            hidden="0",
            cells=[
                dict(address="A1", type="s", value="Description"),
                dict(address="B1", type="s", value="2024"),
                dict(address="C1", type="s", value="2023"),
            ],
        )
        grid = [header]
        for repeat in range(2):
            for rowPosition, orig in enumerate(baseRows):
                rnum = 2 + repeat * len(baseRows) + rowPosition
                cells = []
                for cell in orig["cells"]:
                    column = cell["address"].rstrip("0123456789")
                    cells.append(dict(cell, address=f"{column}{rnum}"))
                grid.append(dict(row=str(rnum), hidden="0", cells=cells))
        sheet = dict(
            sheet=sheetRecord["id"], state="visible", rows=grid, merges=[], sha256=sheetRecord["id"], report_year=2024
        )
        blks = [block for block in analyse(sheet, sheetRecord["id"], 2024) if block.get("status") == "ok"]
        if not blks:
            continue
        block = blks[0]
        dataRows = [row for row in block["rows"] if any(amount["cells"] for amount in row["amounts"].values())]
        sheetId = f"ood|{sheetRecord['id']}"
        for dataRow in dataRows:
            out.append(
                dict(
                    id=f"rescue|{sheetId}|{dataRow['row']}",
                    sheet_id=sheetId,
                    source=sheetRecord["kind"],
                    expect_role="other",
                    n_data=len(dataRows),
                    group="ood",
                    fold=None,
                    role="other",
                    allowed=list(EXPANDED) + [NONE],
                    prompt=mask_statement_and_section(prompt(block, dataRow)),
                    label=None,
                    section="",
                )
            )
    return out


def write(name, rows, outFolder=OUT):
    outFolder.mkdir(parents=True, exist_ok=True)
    with open(outFolder / f"{name}.jsonl", "w", encoding="utf8", newline="\n") as outputStream:
        for row in rows:
            outputStream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def build(tag="", rowsPath=None):
    from sampaguita.model.trainingRows import ROWS, read

    folds = json.loads(FOLDS.read_text(encoding="utf8"))
    books = Books.load()
    outFolder = MODEL / tag / "challenges" if tag else OUT
    rpath = rowsPath or (MODEL / tag / "rows.jsonl" if tag else ROWS)
    sets = dict(
        perturb=perturb(books, folds),
        ood=out_of_distribution_rows(books, folds, read(rpath)),
        unseen=unseen(books, folds),
    )
    if tag:
        sets["split_adversarial"] = split_adversarial(books, folds, tagNeighbors=True)
        sets["split_adversarial_untagged"] = split_adversarial(books, folds, tagNeighbors=False)
        sets["title_rescue"] = title_rescue(books, folds)
    for name, rows in sets.items():
        write(name, rows, outFolder=outFolder)
        print(name, len(rows), "->", outFolder / f"{name}.jsonl")


def out_of_distribution_sheets():
    from sampaguita.structure.statementCascade import analyse

    out = []
    for sheetRecord in load("results/cagayanProofs/ood_sheets.json"):
        sheet = dict(sheet=sheetRecord["id"], state="visible", rows=sheetRecord["rows"], sha256=sheetRecord["id"], report_year=2024)
        blocks = [block for block in analyse(sheet, sheetRecord["id"], 2024) if block.get("status") == "ok"]
        found = [block for block in blocks if block["role"] in ("position", "performance")]
        out.append(dict(id=sheetRecord["id"], kind=sheetRecord["kind"], usable_blocks=len(found)))
    return out
