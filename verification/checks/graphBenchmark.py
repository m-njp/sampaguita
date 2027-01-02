import hashlib
import json
import random
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from pathlib import Path

from sampaguita.accounting import equationTerms, graphBinder, workbookPipeline
from sampaguita.accounting.accountSolver import TIER1, TIER1_UNSCOPED
from sampaguita.clues.graphReadings import open_source
from sampaguita.core.policy import load_policy
from sampaguita.core.shared import RESULTS
from sampaguita.model.classNames import NONE
from sampaguita.model.modelHealth import ROW
from sampaguita.pdfReview.restatementAudit import read_lines
from sampaguita.structure.cellReread import reread
from sampaguita.structure.mathGraph import MAIN, build_graphs
from sampaguita.structure.workbookPanels import PANEL, cagayan_books, development_books, load, structure

FOLDER = RESULTS / "graphBinder"
CHALLENGES = Path("artifacts/model/challenges/wholeSheet")
NONSENSE_SHEETS = Path("results/cagayanProofs/ood_sheets.json")
CODE = [
    *(Path("sampaguita") / name for name in ("accounting/graphBinder.py", "structure/mathGraph.py", "core/auditHarness.py")),
    Path("reference/auditPolicy.json"),
]
TERMS = Path("sampaguita/accounting/equationTerms.py")
GATES = dict(highlights=330, expanded=298, wording=420 / 528)
PARTS = ("region", "wording", "nonsense", "sheets")
REPORT_YEAR = 2024


def fingerprint(lora=""):
    return hashlib.sha256(b"".join(path.read_bytes() for path in CODE) + lora.encode()).hexdigest()[:12]


def region_run(run):
    return f"{run}-{hashlib.sha256(TERMS.read_bytes()).hexdigest()[:6]}"


def harness_for(server, workbook, sheets, year):
    return graphBinder.sheet_harness(server, open_source(workbook, year), sheets, {}, FOLDER / "traces")


def kept_answers(name, run):
    path = FOLDER / f"{name}.{run}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    known = {answer["id"]: answer for answer in read_lines(path)}

    def keep(answer):
        known[answer["id"]] = answer
        with path.open("a", encoding="utf8", newline="\n") as stream:
            stream.write(json.dumps(answer, ensure_ascii=False, default=str) + "\n")

    return known, keep


def side_by_side(server, name, run, answerOf, items):
    known, keep = kept_answers(name, run)
    waiting = [item for item in items if item[0] not in known]
    with ThreadPoolExecutor(server.settings.get("questionsAtOnce", 1)) as pool:
        running = [pool.submit(answerOf, *item) for item in waiting]
        try:
            for finished in as_completed(running):
                keep(finished.result())
                yield f"{name} {len(known)} of {len(items)}"
        finally:
            pool.shutdown(cancel_futures=True)


def region(server, run):
    def answer_of(ident, workbook, sheets, raw):
        blocks, _ = structure(workbook, sheets)

        def again(sheet, cell):
            return reread(raw.get(sheet, {}).get(cell))

        decided, bindings = equationTerms.read_book(blocks, sheets, harness_for(server, workbook, sheets, REPORT_YEAR), again, (REPORT_YEAR, REPORT_YEAR - 1))
        nothing = workbookPipeline.missing(workbook)
        return dict(
            id=ident,
            highlights=workbookPipeline.merge(workbook, nothing, decided),
            expanded=workbookPipeline.expanded(workbook, decided),
            modes=[binding.provenanceMode for binding in bindings],
            gears=[binding.gear for binding in bindings],
            refused=[binding.refused for binding in bindings],
        )

    return side_by_side(server, "region", run, answer_of, [(ident, *book) for ident, book in development_books().items()])


def region_scores(known):
    from sampaguita.blindValidation import expandedGoldAudit
    from sampaguita.blindValidation.highlightScoring import assess

    expandedGoldAudit.check_seal()
    predicted, wide = {}, {}
    for workbook in load(PANEL / "inventory.json"):
        answer = known.get(str(workbook["id"]))
        predicted.update(answer["highlights"] if answer else workbookPipeline.missing(workbook))
        wide.update(answer["expanded"] if answer else {})
    gold = load(PANEL / "review.json")
    printed = {(row["town"], row["line"]): row for row in load(PANEL / "pdf.json")}
    rows, metrics = assess(predicted, gold, printed, set(gold))
    key = load(expandedGoldAudit.OUT / "expanded_gold.json")
    slots = load(expandedGoldAudit.PACKAGE / "slots.json")["slots"]["expanded"]
    scored = expandedGoldAudit.score_expanded(wide, key, slots)
    given = [answer for answer in wide.values() if answer.get("cell")]
    return dict(
        workbooks=len(known),
        highlights=dict(right=metrics["correct"], wrong=metrics["wrong"], asked=len(gold), missed=sorted(slot for slot in gold if not rows[slot]["accepted"])),
        expanded=dict(
            right=scored["counts"].get("correct", 0),
            right_blanks=scored["counts"].get("correct abstention", 0),
            wrong=scored["wrong"],
            asked=len(slots),
            misses=[slot for slot, row in scored["rows"].items() if not row["verdict"].startswith("correct")],
        ),
        every_account=dict(read=len(given), proven=sum(answer["evidence"] in (TIER1, TIER1_UNSCOPED) for answer in given), slots=len(wide)),
        modes=Counter(mode for answer in known.values() for mode in answer["modes"]),
        gears=Counter(gear for answer in known.values() for gear in answer["gears"]),
    )


def all_books():
    books = {str(workbook["book_sha"])[:12]: (workbook, sheets, REPORT_YEAR) for workbook, sheets, _ in development_books().values()}
    return books | {workbook["book_sha"][:12]: (workbook, sheets, workbook["report_year"]) for workbook, sheets in cagayan_books()}


def spread(rows, groupOf):
    chooser, groups = random.Random(5), defaultdict(list)
    for row in rows:
        groups[groupOf(row)].append(row)
    for group in groups.values():
        chooser.shuffle(group)
    rounds = max(map(len, groups.values()))
    return [group[place] for place in range(rounds) for group in groups.values() if place < len(group)]


def caption_cell(blocks, blockId, row):
    block = next(block for block in blocks if block["id"] == blockId)
    cells = {line["row"]: line["caption_cell"] for line in block["rows"]}
    usual = Counter(cell.rstrip("0123456789") for cell in cells.values() if cell).most_common(1)[0][0]
    return block["sheet"], cells[row] or f"{usual}{row}"


def reworded(sheets, sheetName, address, phrase):
    changed = [deepcopy(sheet) if sheet["sheet"] == sheetName else sheet for sheet in sheets]
    for sheet in changed:
        if sheet["sheet"] == sheetName:
            cells = next(row["cells"] for row in sheet["rows"] if str(row["row"]) == address.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
            cell = next((cell for cell in cells if cell["address"] == address), None)
            if cell is None:
                cells.insert(0, cell := dict(address=address))
            cell.update(type="s", value=phrase)
    return changed


def one_line_changed(server, run, name, rows, most):
    books = all_books()

    def answer_of(_, row):
        blockId, _, place = row["host"].rpartition(":r")
        workbook, sheets, year = books[blockId.partition(":")[0]]
        before, _ = structure(workbook, sheets, year)
        changed = reworded(sheets, *caption_cell(before, blockId, int(place)), row["phrase"])
        blocks, _ = structure(workbook, changed, year)
        graph = next(graph for graph in build_graphs(blocks, changed) if graph.blockId == blockId)
        binding = graphBinder.bind_sheet(graph, harness_for(server, workbook, changed, year))
        given = sorted(account for account, where in binding.rows.items() if where == int(place))
        return dict(id=row["id"], phrase=row["phrase"], expect=row["expect"], given=given, mode=binding.provenanceMode, gear=binding.gear, refused=binding.refused, runs=binding.runs)

    return side_by_side(server, name, run, answer_of, [(row["id"], row) for row in rows[:most]])


def wording_rows():
    return spread(read_lines(CHALLENGES / "wording.jsonl"), lambda row: row["phrase"])


def nonsense_rows():
    rows = [dict(row, id=f"{row['id']}|{row['host']}", phrase=ROW.search(row["prompt"])[1], expect=NONE) for row in read_lines(CHALLENGES / "ood.jsonl")]
    return spread(rows, lambda row: row["phrase"])


def outcome(answer):
    wanted = None if answer["expect"] in (None, NONE) else answer["expect"]
    if not answer["given"]:
        return "missed" if wanted else "right"
    return "right" if answer["given"] == [wanted] else "wrong"


def line_scores(known, prepared):
    accounts = [answer for answer in known.values() if answer["expect"] not in (None, NONE)]
    others = [answer for answer in known.values() if answer["expect"] in (None, NONE)]
    return dict(
        measured=len(known),
        prepared=prepared,
        accounts=Counter(map(outcome, accounts)),
        other_lines=Counter(map(outcome, others)),
        wrong=[{name: answer[name] for name in ("phrase", "expect", "given", "id")} for answer in known.values() if outcome(answer) == "wrong"],
        gears=Counter(answer["gear"] for answer in known.values()),
    )


def nonsense_sheets(server, run):
    def answer_of(ident, record):
        workbook = dict(book_sha=record["id"].ljust(12, "0"), town="Town", province="Province")
        sheets = [dict(sheet=record["id"], state="visible", rows=record["rows"], merges=[])]
        blocks, _ = structure(workbook, sheets)
        graphs = [graph for graph in build_graphs(blocks, sheets) if graph.role in MAIN]
        bound = [graphBinder.bind_sheet(graph, harness_for(server, workbook, sheets, REPORT_YEAR)).rows for graph in graphs]
        return dict(id=ident, statements=len(graphs), bound=sum(map(len, bound)))

    return side_by_side(server, "sheets", run, answer_of, [(record["id"], record) for record in load(NONSENSE_SHEETS)])


def verdicts(result):
    region, wording, nonsense, sheets = (result[part] for part in PARTS)
    share = wording["accounts"]["right"] / max(1, sum(wording["accounts"].values()))
    return dict(
        highlights=region["highlights"]["right"] >= GATES["highlights"] and not region["highlights"]["wrong"],
        expanded=region["expanded"]["right"] + region["expanded"]["right_blanks"] >= GATES["expanded"] and not region["expanded"]["wrong"],
        wording=share >= GATES["wording"] and not wording["wrong"],
        nonsense=not nonsense["wrong"] and not sheets["bound"],
        complete=all(result[part]["measured"] == result[part]["prepared"] for part in ("wording", "nonsense")),
    )


def score(run):
    runs = dict.fromkeys(PARTS, run) | dict(region=region_run(run))
    answers = {part: {answer["id"]: answer for answer in read_lines(FOLDER / f"{part}.{runs[part]}.jsonl")} for part in PARTS}
    result = dict(
        run=run,
        policySha256=load_policy().policySha256,
        region=region_scores(answers["region"]),
        wording=line_scores(answers["wording"], len(wording_rows())),
        nonsense=line_scores(answers["nonsense"], len(nonsense_rows())),
        sheets=dict(sheets=len(answers["sheets"]), bound=sum(answer["bound"] for answer in answers["sheets"].values())),
    )
    result["gates"] = verdicts(result)
    (FOLDER / "benchmark.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return result


def measure(server, parts, most, run):
    steps = dict(
        region=lambda: region(server, region_run(run)),
        wording=lambda: one_line_changed(server, run, "wording", wording_rows(), most),
        nonsense=lambda: one_line_changed(server, run, "nonsense", nonsense_rows(), most),
        sheets=lambda: nonsense_sheets(server, run),
    )
    for part in parts:
        yield from steps[part]()
