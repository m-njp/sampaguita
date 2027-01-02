import json
import re
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from sampaguita.accounting import workbookPipeline
from sampaguita.accounting.accountSolver import (
    COMPOSITION,
    TIER1,
    TIER1_UNSCOPED,
    TIER2,
    conflict,
    cross_checks,
    performance_checks,
    tier,
)
from sampaguita.blindValidation import blindFiles, blindIngest, freshBlindRun
from sampaguita.core.shared import sha
from sampaguita.discovery.unknownCaptions import unknown_rows
from sampaguita.model.classNames import EXPANDED, LABELS
from sampaguita.model.faceStatementOntology import LOOKUP, OUTSIDE, account_of
from sampaguita.model.rowPrompts import prompt
from sampaguita.model.trainingLabels import label_book
from sampaguita.pdfReview.narrativeSearch import amounts
from sampaguita.readers.statementColumns import norm
from sampaguita.structure.statementCascade import classify
from sampaguita.structure.workbookPanels import PANEL, development_books, load, structure

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_WORKBOOK = dict(id="T1", book_sha="0" * 64, town="Sample", province="Sample Province")


def sheet(name, grid):
    rows = []
    for rowNumber, line in enumerate(grid, 1):
        cells = []
        for columnNumber, cellValue in enumerate(line, 1):
            if cellValue is None or cellValue == "":
                continue
            address = f"{get_column_letter(columnNumber)}{rowNumber}"
            kind, value = ("s", cellValue) if isinstance(cellValue, str) else ("n", str(cellValue))
            cells.append(dict(address=address, type=kind, value=value))
        rows.append(dict(row=str(rowNumber), hidden="0", cells=cells))
    return dict(sheet=name, state="visible", rows=rows, merges=[])


def raw_of(sheets):
    return {
        sheet["sheet"]: {
            cell["address"]: float(cell["value"]) if cell["type"] == "n" else cell["value"]
            for row in sheet["rows"]
            for cell in row["cells"]
        }
        for sheet in sheets
    }


def position():
    return sheet(
        "SFP",
        [
            ["MUNICIPALITY OF SAMPLE"],
            ["STATEMENT OF FINANCIAL POSITION"],
            ["As at December 31, 2024"],
            [],
            ["", "Note", "2024", "2023"],
            ["ASSETS"],
            ["Current Assets"],
            ["Cash and Cash Equivalents", "", 1000.00, 900.00],
            ["Receivables", "", 2000.00, 1900.00],
            ["Inventories", "", 300.00, 250.00],
            ["Prepayments and Deferred Charges", "", 24.00, 23.00],
            ["Total Current Assets", "", 3324.00, 3073.00],
            ["Non-Current Assets"],
            ["Receivables", "", 700.00, 650.00],
            ["Property, Plant and Equipment", "", 5000.00, 4000.00],
            ["Total Non-Current Assets", "", 5700.00, 4650.00],
            ["TOTAL ASSETS", "", 9024.00, 7723.00],
            ["LIABILITIES"],
            ["Current Liabilities"],
            ["Financial Liabilities", "", 1000.00, 800.00],
            ["Total Current Liabilities", "", 1000.00, 800.00],
            ["Non-Current Liabilities"],
            ["Loans Payable", "", 500.00, 400.00],
            ["Total Non-Current Liabilities", "", 500.00, 400.00],
            ["TOTAL LIABILITIES", "", 1500.00, 1200.00],
            ["NET ASSETS/EQUITY"],
            ["Accumulated Surplus/(Deficit)", "", 7524.00, 6523.00],
            ["TOTAL NET ASSETS/EQUITY", "", 7524.00, 6523.00],
            ["TOTAL LIABILITIES AND NET ASSETS/EQUITY", "", 9024.00, 7723.00],
        ],
    )


def performance(mooe=1000.00):
    return sheet(
        "SFPerf",
        [
            ["MUNICIPALITY OF SAMPLE"],
            ["STATEMENT OF FINANCIAL PERFORMANCE"],
            ["For the Year Ended December 31, 2024"],
            [],
            ["", "Note", "2024", "2023"],
            ["Revenue"],
            ["Tax Revenue", "", 1000.00, 900.00],
            ["Shares, Grants and Donations", "", 4000.00, 3600.00],
            ["Total Revenue", "", 5000.00, 4500.00],
            ["Less: Current Operating Expenses"],
            ["Personal Services", "", 2000.00, 1800.00],
            ["Maintenance and Other Operating Expenses", "", mooe, 900.00],
            ["Financial Expenses", "", 100.00, 90.00],
            ["Non-Cash Expenses", "", 400.00, 360.00],
            ["Total Current Operating Expenses", "", 3500.00, 3150.00],
            ["Surplus (Deficit) from Current Operations", "", 1500.00, 1350.00],
        ],
    )


def extract(sheets):
    blocks, _ = structure(SAMPLE_WORKBOOK, sheets, 2024)
    return blocks, workbookPipeline.extract(SAMPLE_WORKBOOK, blocks, {}, raw_of(sheets), EXPANDED)


def test_aliases_extend_and_claim_outside_lines():
    assert LOOKUP[norm("Receivables")] == "receivable"
    assert LOOKUP[norm("Cash and Cash Equivalents")] == "cash"
    assert LOOKUP[norm("Personal Services")] == "personnel"
    assert LOOKUP[norm("Total Assets")] == "assets"
    assert LOOKUP[norm("Subsidy to Other Funds")] == "subsidy_out" and "subsidy_out" in OUTSIDE
    assert not set(OUTSIDE) & set(LABELS)


@pytest.mark.parametrize(
    "printed,account",
    [
        ("Total Current Liabilties", "current_liabilities"),
        ("Total Current Laibilities", "current_liabilities"),
        ("Finanncial Expenses", "financial_expenses"),
        ("Property, Plant & Equipment", "ppe"),
        ("Total Noncurrent Assets", "noncurrent_assets"),
        ("Transfers, Assistance and Subsidy of", None),
        ("Total Current Liens", None),
        ("Cash in Vault", None),
        ("", None),
    ],
)
def test_one_slipped_letter_in_a_long_word_is_read_and_nothing_looser(printed, account):
    assert account_of(norm(printed)) == account


def test_section_and_subsection_vetoes():
    perf, position = dict(role="performance"), dict(role="position")

    def row(section, sub=""):
        return dict(section=section, subsection=sub, combined=False, levels={})

    assert conflict(perf, row("revenue"), "transfer_out") == "section_conflict"
    assert conflict(perf, row("revenue"), "surplus") == "section_conflict"
    assert conflict(perf, row("other"), "transfer_out") is None
    assert conflict(position, row("assets", "noncurrent"), "receivable") == "subsection_conflict"
    assert conflict(position, row("assets", "current"), "receivable") is None
    assert conflict(position, row("assets", "current"), "ppe") is None


def test_leaf_lines_fill_from_aliases_and_noncurrent_receivables_stay_out():
    sheets = [position(), performance()]
    _, decided = extract(sheets)
    got = {
        cls: decided[cls, 2024].get("cell")
        for cls in ("cash", "receivable", "inventories", "personnel", "mooe", "tax")
    }
    assert got == dict(
        cash="C8", receivable="C9", inventories="C10", personnel="C11", mooe="C12", tax="C7"
    )
    assert decided["revenue", 2024]["cell"] == "C9" and decided["expense", 2024]["cell"] == "C15"


def test_expense_composition_is_exact_math_and_never_fails():
    values = dict(
        expense=Decimal(3500),
        personnel=Decimal(2000),
        mooe=Decimal(1000),
        financial_expenses=Decimal(100),
        noncash_expenses=Decimal(400),
    )
    block = dict(rows=[])
    assert performance_checks(block, 2024, values, {}) == [(COMPOSITION, True, Decimal(0))]
    assert performance_checks(block, 2024, dict(values, mooe=Decimal(999)), {}) == []
    _, decided = extract([performance()])
    assert decided["personnel", 2024]["evidence"] == TIER1_UNSCOPED
    assert decided["expense", 2024]["evidence"] == TIER1_UNSCOPED
    _, decided = extract([performance(mooe=999.00)])
    assert decided["personnel", 2024]["cell"] == "C11"
    assert decided["personnel", 2024]["evidence"] == TIER2


def test_tier_tags():
    holds = [dict(name="cash = closing cash in cash flows", holds=True)]
    assert tier("cash", holds) == TIER1
    assert tier("cash", [dict(holds[0], holds=False)]) == TIER2
    assert tier("receivable", holds) == TIER2


def other_statement(role, *amountsOfRows):
    rows = [dict(row=number, amounts={2024: dict(cells=[dict(type="n", value=value)] if value else [])}) for number, value in enumerate(amountsOfRows, 1)]
    return dict(status="ok", role=role, rows=rows)


def test_a_closing_balance_is_proven_by_the_last_amount_whatever_its_words():
    flows = other_statement("cashflow", "400", "600", "1000", "0", None)
    assert cross_checks([flows], "cash", 2024, Decimal(1000)) == [("cash = closing cash in cash flows", True, Decimal(0))]
    assert cross_checks([flows], "cash", 2024, Decimal(600)) == []
    assert cross_checks([flows], "equity", 2024, Decimal(1000)) == cross_checks([flows], "ppe", 2024, Decimal(1000)) == []


def test_uniqueness_labels_prepayments_none():
    blocks, _ = structure(SAMPLE_WORKBOOK, [position(), performance()], 2024)
    labels = label_book(blocks, (2024, 2023))
    byCaption = {}
    for block in blocks:
        for row in block["rows"]:
            if row["id"] in labels:
                byCaption.setdefault(row["caption"], []).append(labels[row["id"]])
    assert [row["label"] for row in byCaption["Prepayments and Deferred Charges"]] == ["none"]
    assert byCaption["Prepayments and Deferred Charges"][0]["votes"]["U"] == "none"
    assert [row["label"] for row in byCaption["Cash and Cash Equivalents"]] == ["cash"]
    assert [row["label"] for row in byCaption["Receivables"]] == ["receivable", None]
    assert [row["label"] for row in byCaption["Personal Services"]] == ["personnel"]


def test_prompts_carry_no_amounts():
    blocks, _ = structure(SAMPLE_WORKBOOK, [position(), performance()], 2024)
    for block in blocks:
        if block.get("status") != "ok":
            continue
        cells = {
            Decimal(cell["value"]) for row in block["rows"] for amount in row["amounts"].values() for cell in amount["cells"]
        }
        for row in block["rows"]:
            if any(amount["cells"] for amount in row["amounts"].values()):
                text = prompt(block, row)
                assert row["caption"] in text
                assert not {value for _, value in amounts(text)} & cells, text


def test_only_rows_nobody_named_count_as_unknown():
    blocks, _ = structure(SAMPLE_WORKBOOK, [position()], 2024)
    found = {row["text"] for row in unknown_rows(blocks, set(), "book", "group")}
    assert "Financial Liabilities" in found and "Receivables" not in found
    place = next(row["row"] for row in blocks[0]["rows"] if row["caption"] == "Financial Liabilities")
    assert found - {row["text"] for row in unknown_rows(blocks, {("SFP", place)}, "book", "group")} == {"Financial Liabilities"}


def test_expanded_gold_is_sealed_before_any_model_output():
    from sampaguita.blindValidation.expandedGoldAudit import OUT, check_seal

    seal = check_seal()
    assert seal["label"] == "AI-reviewed, pending independent sign-off"
    reread = load(OUT / "expanded_reread.json")
    assert sum(value == "verified" for value in reread.values()) == len(load(OUT / "expanded_gold.json")) == 298
    assert len(reread) == 308


def test_first_pass_replays_byte_identically():
    books, base = development_books(), {}
    for workbook in load(PANEL / "inventory.json"):
        ident = str(workbook["id"])
        base |= workbookPipeline.baseline(workbook, *books[ident][1:]) if ident in books else workbookPipeline.missing(workbook)
    replayed = json.dumps(base, ensure_ascii=False, sort_keys=True, default=str, indent=1, allow_nan=False).encode()
    assert len(base) == 400 and json.loads(replayed) == load(PANEL / "deterministic.json")
    assert replayed.strip() == (PANEL / "deterministic.json").read_bytes().strip()


def test_no_hard_coded_cases():
    inventory = load(ROOT / "results/regionOnePanel/inventory.json")
    gold = load(ROOT / "results/regionOnePanel/review.json")
    expanded = load(ROOT / "results/dashboard/development/expanded_gold.json")
    folds = load(ROOT / "artifacts/model/folds.json")
    towns = {item["town"] for item in inventory} | {fold.split("|")[1] for fold in folds}
    ids = {str(item["id"]) for item in inventory}
    files = {Path(item["book"]).name for item in inventory if "book" in item}
    cells = (
        {goldCell["cell"] for goldCell in [*gold.values(), *expanded.values()]}
        - {None, ""}
        - {f"G{position}" for position in range(1, 10)}
    )
    values = {
        str(Decimal(goldCell["value"]).quantize(Decimal("0.01"))) for goldCell in [*gold.values(), *expanded.values()]
    }
    values = {value for value in values if abs(Decimal(value)) >= 1000}
    paths = [
        *(ROOT / "sampaguita/model").glob("*.py"),
        *(ROOT / "sampaguita/structure").glob("*.py"),
        ROOT / "sampaguita/accounting/accountSolver.py",
        ROOT / "sampaguita/accounting/workbookPipeline.py",
        ROOT / "sampaguita/blindValidation/expandedGoldAudit.py",
    ]
    for path in sorted(paths):
        source = path.read_text(encoding="utf8")
        for town in towns:
            assert not re.search(rf"(?i)\b{re.escape(town)}\b", source), (path.name, town)
        for identifier in ids:
            assert not re.search(rf"\b{identifier}\b", source), (path.name, identifier)
        for file in files:
            assert file not in source, (path.name, file)
        for cell in cells:
            assert not re.search(rf"\b{cell}\b", source), (path.name, cell)
        for value in values:
            assert value not in source and value.replace(".", ",") not in source, (path.name, value)


def test_a_stopped_blind_reading_goes_on_where_it_ended(monkeypatch, tmp_path):
    monkeypatch.setattr(blindFiles, "PATHS", dict(blind=tmp_path / "blind", work=tmp_path / "work"))
    asked = []

    def read_member(server, member):
        asked.append(member["id"])
        if server.stops and len(asked) == 2:
            raise RuntimeError("stopped")
        return dict(id=member["id"], book_sha=member["book_sha"], highlights={}, expanded={}, named=[], modes=[])

    monkeypatch.setattr(freshBlindRun, "read_member", read_member)
    inventory = [dict(id="one", book="one.xlsx", book_sha="1"), dict(id="none"), dict(id="two", book="two.xlsx", book_sha="2")]
    with pytest.raises(RuntimeError, match="stopped"):
        freshBlindRun.read_members(SimpleNamespace(stops=True), inventory)
    assert set(freshBlindRun.read_members(SimpleNamespace(stops=False), inventory)) == {"one", "two"}
    assert asked == ["one", "two", "two"]


def test_extra_panel_ingests_from_a_manifest(monkeypatch, tmp_path):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    workbook = Workbook()
    workbook.active.title = "SFP"
    workbook.active["A1"] = "STATEMENT OF FINANCIAL POSITION"
    workbook.save(inputs / "Alpha-FS-2024.xlsx")
    (inputs / "Alpha-ES-2024.pdf").write_bytes(b"%PDF-1.4 synthetic")
    workbook.active["A2"] = "Beta"
    workbook.save(tmp_path / "beta.xlsx")
    with ZipFile(inputs / "Beta-AAR-2024.zip", "w") as zipArchive:
        zipArchive.write(tmp_path / "beta.xlsx", "Beta-FS-2024.xlsx")
        zipArchive.writestr("Beta-Notes.docx", b"x")
    (inputs / "manifest.csv").write_text(
        "province,municipality,file,kind\n"
        "Province A,Alpha,Alpha-FS-2024.xlsx,workbook\n"
        "Province A,Alpha,Alpha-ES-2024.pdf,summary\n"
        "Province B,Beta,Beta-AAR-2024.zip,archive\n",
        encoding="utf8",
    )
    extra = dict(blind=tmp_path / "blind" / "extra", work=tmp_path / "work")
    monkeypatch.setattr(blindFiles, "EXTRA", extra)
    monkeypatch.setattr(blindIngest, "EXTRA", extra)
    monkeypatch.setattr(blindFiles, "PATHS", dict(blindFiles.PATHS))
    blindFiles.use_extra()
    assert blindFiles.extra() and blindFiles.blind() == extra["blind"]
    known = {panel: dict(hashes=set(), names=set(), templates=set()) for panel in ("development", "cagayan")}
    inventory, checks = blindIngest.ingest(inputs, known)
    strata = {item["town"]: item["stratum"] for item in inventory}
    assert strata == {"Alpha": "panel", "Beta": "workbook only"}
    alpha = next(item for item in inventory if item["town"] == "Alpha")
    assert (blindFiles.blind() / alpha["book"]).read_bytes() == (inputs / "Alpha-FS-2024.xlsx").read_bytes()
    assert (blindFiles.blind() / alpha["summary"]).read_bytes().startswith(b"%PDF")
    assert checks["panel"] == "extra (secondary, never gated)" and checks["main_panel_overlap"] == []
    lock = blindFiles.saved("lock")
    assert blindIngest.PROTOCOL.as_posix() in lock and lock["inputs/manifest.csv"] == sha(inputs / "manifest.csv")
    blindFiles.check_seal("lock")
    duplicateFolder = tmp_path / "dup"
    duplicateFolder.mkdir()
    for fileName in ("Alpha-FS-2024.xlsx", "Alpha-ES-2024.pdf"):
        (duplicateFolder / fileName).write_bytes((inputs / fileName).read_bytes())
    (duplicateFolder / "Gamma-FS.xlsx").write_bytes((inputs / "Alpha-FS-2024.xlsx").read_bytes())
    (duplicateFolder / "manifest.csv").write_text(
        "province,municipality,file,kind\nP,Alpha,Alpha-FS-2024.xlsx,workbook\nP,Alpha,Alpha-ES-2024.pdf,summary\n"
        "P,Gamma,Gamma-FS.xlsx,workbook\nP,Gamma,Alpha-ES-2024.pdf,summary\n",
        encoding="utf8",
    )
    monkeypatch.setattr(blindFiles, "PATHS", dict(blind=tmp_path / "dupblind", work=tmp_path / "dupwork"))
    monkeypatch.setattr(blindFiles, "EXTRA", dict(blindFiles.PATHS))
    dupes, checks = blindIngest.ingest(duplicateFolder, known)
    assert {duplicate["stratum"] for duplicate in dupes} == {"excluded duplicate source"} and checks["duplicate_sources"]
    (inputs / "manifest.csv").write_text(
        "province,municipality,file,kind\nP,T,x.pdf,report\n", encoding="utf8"
    )
    with pytest.raises(ValueError, match="kind must be one of"):
        blindIngest.manifest(inputs)


def singular_headings(totalLiabilities):
    return sheet(
        "SFP",
        [
            ["MUNICIPALITY OF SAMPLE"],
            ["STATEMENT OF FINANCIAL POSITION"],
            ["As at December 31, 2024"],
            ["ASSETS", "Note", "2024", "2023"],
            ["Current Asset"],
            ["Cash and Cash Equivalents", "", 1000.00, 900.00],
            ["Total Current Assets", "", 1000.00, 900.00],
            ["Non-Current Asset"],
            ["Property, Plant and Equipment", "", 4000.00, 3500.00],
            ["Total Non-Current Assets", "", 4000.00, 3500.00],
            ["TOTAL ASSETS", "", 5000.00, 4400.00],
            ["LIABILITIES"],
            ["Current Liability"],
            ["Financial Liabilities", "", 1000.00, 800.00],
            ["Total Current Liabilities", "", 1000.00, 800.00],
            ["Non-Current Liability"],
            ["Financial Liabilities", "", 500.00, 400.00],
            ["TOTAL LIABILITIES", "", totalLiabilities, 1200.00],
            ["NET ASSETS/EQUITY"],
            ["Government Equity - Beg.", "", 3100.00, 2900.00],
            ["TOTAL NET ASSETS/EQUITY", "", 3500.00, 3200.00],
            ["TOTAL LIABILITIES AND NET ASSETS/EQUITY", "", 5000.00, 4400.00],
        ],
    )


def test_parser_header_seeding_singular_sections_and_single_line_noncurrent():
    assert classify("STATEMENT OF CHANGES IN NET ASSET/EQUITY") == "changes"
    assert classify("STATEMENT OF NET ASSETS EQUITY") == "changes"
    blocks, decided = extract([singular_headings(1500.00)])
    positionBlock = next(block for block in blocks if block["role"] == "position")
    cash = next(row for row in positionBlock["rows"] if row["caption"] == "Cash and Cash Equivalents")
    assert cash["section"] == "assets" and cash["subsection"] == "current"
    assert decided["noncurrent_liabilities", 2024]["value"] == "500.00"
    assert decided["noncurrent_liabilities", 2024]["evidence"] == TIER1_UNSCOPED
    assert decided["equity", 2024]["value"] == "3500.00"
    assert (
        LOOKUP[norm("Government Equity - Beg.")] == "beginning_equity" and "beginning_equity" in OUTSIDE
    )
    _, broken = extract([singular_headings(1510.00)])
    assert broken["noncurrent_liabilities", 2024].get("value") is None
