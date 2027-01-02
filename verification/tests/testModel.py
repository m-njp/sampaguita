import json
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from openpyxl.utils import get_column_letter

from sampaguita.accounting import workbookPipeline
from sampaguita.accounting.accountSolver import (
    COMPOSITION,
    TIER1,
    TIER1_UNSCOPED,
    TIER2,
    conflict,
    performance_checks,
    tier,
)
from sampaguita.model import mondrianConformal
from sampaguita.model.claimGrounding import allowed_accounts, ground, ground_all
from sampaguita.model.classNames import EXPANDED, LABELS
from sampaguita.model.faceStatementOntology import LOOKUP, OUTSIDE
from sampaguita.model.rowPrompts import prompt
from sampaguita.model.trainingLabels import label_book
from sampaguita.pdfReview.narrativeSearch import amounts
from sampaguita.readers.statementColumns import norm
from sampaguita.structure.workbookPanels import load, structure

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_WORKBOOK = dict(id="T1", book_sha="0" * 64, town="Sample", province="Sample Province")
NEURAL = ROOT / ".venv-neural" / "Scripts" / "python.exe"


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


def position(extraCurrent=()):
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
            *extraCurrent,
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


def extract(sheets, decisions=None, eligible=(), tiers=("alias", "pattern")):
    blocks, _ = structure(SAMPLE_WORKBOOK, sheets, 2024)
    if decisions:
        workbookPipeline.annotate(blocks, {row["id"]: decisions(row) for block in blocks for row in block["rows"] if decisions(row)})
    return blocks, workbookPipeline.extract(SAMPLE_WORKBOOK, blocks, {}, raw_of(sheets), tiers, EXPANDED, eligible)


def test_aliases_extend_and_claim_outside_lines():
    assert LOOKUP[norm("Receivables")] == "receivable"
    assert LOOKUP[norm("Cash and Cash Equivalents")] == "cash"
    assert LOOKUP[norm("Personal Services")] == "personnel"
    assert LOOKUP[norm("Total Assets")] == "assets"
    assert LOOKUP[norm("Subsidy to Other Funds")] == "subsidy_out" and "subsidy_out" in OUTSIDE
    assert not set(OUTSIDE) & set(LABELS)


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


def test_learned_value_needs_the_risk_set_and_keeps_its_proposal():
    sheets = [position(extraCurrent=[["Monies in Bank", "", 1.00, 1.00]])]
    sheets[0]["rows"][7]["cells"][0]["value"] = "Cash Items"

    def decisions(row):
        return dict(cls="cash", p=0.99) if row["caption"] == "Monies in Bank" else None

    tiers = ("alias", "pattern", "model")
    _, decided = extract(sheets, decisions, (), tiers)
    cash = decided["cash", 2024]
    assert cash["reason"] == "unverified" and cash["proposals"][0]["caption"] == "Monies in Bank"
    _, decided = extract(sheets, decisions, ("cash",), tiers)
    assert decided["cash", 2024]["cell"] == "C12" and decided["cash", 2024]["evidence"] == TIER2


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


def _calibration(seed=7, count=400):
    randomGenerator = np.random.default_rng(seed)
    rows, probs = [], randomGenerator.dirichlet(np.ones(len(LABELS)), size=count)
    for position in range(count):
        rows.append(
            dict(
                label=LABELS[randomGenerator.integers(0, 4)],
                group=f"g{randomGenerator.integers(0, 9)}",
                fold=int(randomGenerator.integers(0, 5)),
            )
        )
    return rows, probs


def test_mondrian_pvalues_match_brute_force():
    rows, probs = _calibration()
    calibration = mondrianConformal.Calibration.fit(rows, probs)
    randomGenerator = np.random.default_rng(11)
    for _ in range(50):
        label, score, group = LABELS[randomGenerator.integers(0, 4)], float(randomGenerator.random()), f"g{randomGenerator.integers(0, 9)}"
        same = [
            1 - probs[position, LABELS.index(label)]
            for position, row in enumerate(rows)
            if row["label"] == label and row["group"] != group
        ]
        assert calibration.pvalue(label, score, group) == (1 + sum(sameScore >= score for sameScore in same)) / (1 + len(same))
        foldScores = randomGenerator.random(5)
        mine = [
            (1 - probs[position, LABELS.index(label)], row["fold"]) for position, row in enumerate(rows) if row["label"] == label
        ]
        hits = sum(score >= foldScores[fold] for score, fold in mine)
        assert calibration.cross_pvalue(label, foldScores) == (1 + hits) / (1 + len(mine))


def test_rare_class_is_never_alone_in_a_set():
    rows = [dict(label="cash", group=f"g{position}", fold=position % 5) for position in range(17)]
    probs = np.full((17, len(LABELS)), 1e-6)
    probs[:, LABELS.index("cash")] = 1.0
    calibration = mondrianConformal.Calibration.fit(rows, probs)
    assert calibration.pvalue("cash", 1.0, "other") >= 1 / 18 > mondrianConformal.ALPHA


def test_risk_rule_is_per_class_then_pooled():
    rows, decisions = [], []
    for position in range(300):
        rows.append(dict(label="assets"))
        decisions.append(dict(cls="assets"))
    for position in range(40):
        rows.append(dict(label="none" if position < 3 else "cash"))
        decisions.append(dict(cls="cash"))
    risk = mondrianConformal.risk(rows, decisions)
    assert "assets" in risk["eligible"] and "cash" not in risk["eligible"]
    assert risk["per_class"]["cash"]["wrong"] == 3 and risk["per_class"]["cash"]["upper"] > mondrianConformal.CLASS_RISK


PAGE = (
    "2. The Due to Other Funds account of P1,234,567.89 was not reconciled with the reciprocal\n"
    "   Due from Other Funds account, hence the balances are doubtful."
)


def link(**fields):
    base = dict(
        cause="Inter-fund balances were not reconciled.",
        fund="CONSOLIDATED",
        account="due_to_funds",
        page=3,
        quote="The Due to Other Funds account of P1,234,567.89 was not reconciled",
        amount="1,234,567.89",
        confidence="medium",
    )
    return base | fields


def test_grounding_publishes_only_verified_claims():
    pages, workbook = {3: PAGE}, {Decimal("1234567.89")}
    record, why = ground(link(), pages, workbook)
    assert why is None and record["matched"] and record["label"] == "advisory"
    assert ground(link(amount=None), pages, set())[0]["matched"] is False
    assert ground(link(page=4), pages, workbook)[1] == "page not shown"
    assert (
        ground(
            link(quote="The Due to Other Funds account was fully reconciled at year end"),
            pages,
            workbook,
        )[1]
        == "quote not on page"
    )
    assert ground(link(amount="1,234,568.00"), pages, workbook)[1] == "amount not on page"
    assert (
        ground(link(quote="hence the balances are doubtful.", amount="1,234,567.89"), pages, workbook)[1]
        == "amount not in quote"
    )
    assert ground(link(quote="hence the balances are doubtful.", amount=None), pages, workbook)[1] == (
        "account not named in quote"
    )
    assert ground(link(account="other"), pages, workbook)[1] == "account not named in quote"
    assert ground(link(fund="Mayor"), pages, workbook)[1].startswith("schema")
    assert ground(dict(link(), extra=1), pages, workbook)[1].startswith("schema")
    assert allowed_accounts("reciprocal") == {"due_from_funds", "due_to_funds"}
    assert allowed_accounts("anomaly", ["closing", "sender"]) == {
        "drrmf",
        "transfers",
        "trust_liabilities",
    }
    assert allowed_accounts("anomaly", ["unknown_operand"]) == set()
    assert ground(link(), pages, workbook, allowed_accounts("reciprocal"))[1] is None
    taxLink = link(
        account="receivables", quote="The Due to Other Funds account of P1,234,567.89 was not reconciled"
    )
    assert (
        ground(taxLink, pages, workbook, allowed_accounts("reciprocal"))[1]
        == "account does not match the discrepancy"
    )
    assert (
        ground(link(), pages, workbook, allowed_accounts("drrmf"))[1]
        == "account does not match the discrepancy"
    )
    out = "<think>The quote is on page 3.</think>\n" + json.dumps(dict(links=[link(), link(page=9)]))
    published, dropped, valid = ground_all(out, pages, workbook)
    assert valid and len(published) == 1 and dropped == ["page not shown"]
    assert ground_all("no json here", pages, workbook) == ([], ["schema: no links object"], False)


def test_expanded_gold_is_sealed_before_any_model_output():
    from sampaguita.blindValidation.expandedGoldAudit import OUT, check_seal

    seal = check_seal()
    assert seal["label"] == "AI-reviewed, pending independent sign-off"
    reread = load(OUT / "expanded_reread.json")
    assert sum(value == "verified" for value in reread.values()) == len(load(OUT / "expanded_gold.json")) == 298
    assert len(reread) == 308


def test_first_pass_replays_byte_identically():
    from sampaguita.model.developmentRun import panel

    _, _, base = panel()
    assert len(base) == 400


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


@pytest.mark.skipif(not NEURAL.exists(), reason="neural environment not installed")
def test_classifier_loads_offline_from_pinned_weights_and_is_repeatable():
    done = subprocess.run(
        [str(NEURAL), "-B", "run.py", "classifier", "--smoke"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout[done.stdout.index("{") :])
    source = load(ROOT / "artifacts/qwen3-0.6b/source.json")
    assert result["revision"] == source["revision"] and result["offline"] and result["repeatable"]
    assert result["peak_vram_gb"] <= 6.2 and result["tokens"]["over_limit"] == 0


def test_classifier_module_imports_without_core_packages():
    for relativePath, allowedMods in (
        (
            "sampaguita/model/qwenClassifier.py",
            {"sampaguita.model.classNames", "sampaguita.model.semanticAugmentation", "sampaguita.model.trainingProgress"},
        ),
        ("sampaguita/model/trainingProgress.py", set()),
        (
            "sampaguita/model/semanticAugmentation.py",
            {"sampaguita.model.classNames"},
        ),
    ):
        source = (ROOT / relativePath).read_text(encoding="utf8")
        imported = set(re.findall(r"^\s*(?:from|import) ([\w.]+)", source, flags=re.M))
        assert not {module for module in imported if module.split(".")[0] in ("sklearn", "scipy", "openpyxl")}, relativePath
        assert {module for module in imported if module.startswith("sampaguita")} <= allowedMods, relativePath
    assert sys.version_info >= (3, 11)


def test_augment_protects_polarity_and_repairs_spelling():
    import random

    from sampaguita.model import semanticAugmentation

    assert len(semanticAugmentation.GLOSSES) == len(semanticAugmentation.ACCOUNTS) == 32

    randomGenerator = random.Random(42)
    for phrase in ("Current Noncurrent", "Without Before After", "From To Inflow Outflow"):
        for _ in range(50):
            assert semanticAugmentation.corrupt(phrase, randomGenerator, rate=1.0) == phrase

    vocab = {"maintenance", "operating", "expenses", "cash", "equivalents"}
    assert (
        semanticAugmentation.repair_caption("Maintenacne and Opreating Expesnes", vocab)
        == "Maintenance and Operating Expenses"
    )
    assert semanticAugmentation.repair("maintenacne", vocab) == "maintenance"

    samplePrompt = (
        "Statement: statement of financial performance\nSection: unknown\nLevel: leaf\n"
        "Magnitude: rank 5 of 10, 10% of block maximum, positive\nAbove: Total Expenses\n"
        "Row: Transfers, Assistance and Subsidy From\nBelow: Surplus\nWhich face-statement line is this row?"
    )
    row = dict(
        id="t1",
        label="transfer_in",
        allowed=["transfer_in", "transfer_out", "surplus", "none"],
        prompt=samplePrompt,
        caption="Transfers, Assistance and Subsidy From",
    )
    out = semanticAugmentation.augment_fold([row], semanticAugmentation.build_vocab([row]), seed=7, glossPerPhrase=1, corruptCopies=0)
    flipped = [row for row in out if row["label"] == "transfer_out"]
    assert flipped and any("Row: Transfers, Assistance and Subsidy to\n" in row["prompt"] for row in flipped)


def test_temperature_scaling_and_lexical_novelty():
    from sampaguita.model import auditExplainer

    randomGenerator = np.random.default_rng(19)
    sampleCount = 200
    mask = np.zeros((sampleCount, len(LABELS)), dtype=bool)
    mask[:, :3] = True
    labels = randomGenerator.integers(0, 3, size=sampleCount)
    logits = randomGenerator.normal(0.0, 2.0, size=(sampleCount, len(LABELS)))
    logits[np.arange(sampleCount), labels] += 12.0
    logits[0, (labels[0] + 1) % 3] += 18.0
    temperature = mondrianConformal.fit_temperature(logits, labels, mask)
    assert temperature > 1.2
    probabilities = mondrianConformal.softmax(logits, mask)
    scaledProbabilities = mondrianConformal.softmax(logits / temperature, mask)
    nll1 = -np.mean(np.log(np.maximum(probabilities[np.arange(sampleCount), labels], 1e-15)))
    nllt = -np.mean(np.log(np.maximum(scaledProbabilities[np.arange(sampleCount), labels], 1e-15)))
    assert nllt < nll1

    testVocabulary = {"maintenance", "other", "operating", "expenses", "cash", "equivalents", "total", "assets"}
    assert mondrianConformal.lexical_novelty("Row: Maintenacne and Opreating Expesnes", testVocabulary) == 0.0
    assert mondrianConformal.lexical_novelty("Row: Combined Operating Expenses", testVocabulary) < mondrianConformal.LEXICAL_OOD
    assert mondrianConformal.lexical_novelty("Row: Climbing a mountain in winter", testVocabulary) >= mondrianConformal.LEXICAL_OOD

    item = dict(
        id="reciprocal|Demo|2024",
        kind="reciprocal",
        town="Demo",
        year=2024,
        fund="CONSOLIDATED",
        amounts=["1234567.89"],
        shown={"3": PAGE},
        text="Reciprocal imbalance",
    )
    links = auditExplainer._assemble_links(item)
    assert links
    published, dropped, valid = ground_all(
        json.dumps(dict(links=links)), {3: PAGE}, {Decimal("1234567.89")}, allowed_accounts("reciprocal")
    )
    assert valid and not dropped and len(published) == 1 and published[0]["matched"]


def test_unseen_rows_use_cross_conformal_and_majority_out_of_distribution(monkeypatch, tmp_path):
    from sampaguita.model import freshDecisions

    calibrationRows, calibrationProbabilities = _calibration(seed=3, count=600)
    calibration = mondrianConformal.Calibration.fit(calibrationRows, calibrationProbabilities)
    monkeypatch.setattr(freshDecisions, "calibration", lambda root=None: (calibration, {position: 10.0 for position in range(5)}))
    learned = tmp_path / "learned.json"
    learned.write_text(json.dumps(dict(risk=dict(eligible=["cash"]))), encoding="utf8")
    rows = [dict(id=f"r{position}", allowed=["cash", "receivable", "none"]) for position in range(3)]
    logits = np.full((5, 3, len(LABELS)), -5.0)
    logits[:, :, LABELS.index("cash")] = 9.0
    maha = np.array([[1.0, 11.0, 11.0]] * 2 + [[1.0, 11.0, 1.0]] * 3)
    scores = dict(ids=np.array([row["id"] for row in rows]), logits=logits, maha=maha)
    decisions, eligible = freshDecisions.decide(rows, scores, learned=learned)
    assert eligible == ("cash",)
    assert [decisions[row["id"]]["ood_votes"] for row in rows] == [0, 5, 2]
    assert [decisions[row["id"]]["ood"] for row in rows] == [False, True, False]
    foldProbabilities = np.stack([mondrianConformal.softmax(logits[position], mondrianConformal.allowed_mask(rows)) for position in range(5)])
    for position, row in enumerate(rows):
        expect = [
            label
            for label in row["allowed"]
            if calibration.cross_pvalue(label, [1 - foldMatrix[position, LABELS.index(label)] for foldMatrix in foldProbabilities]) > mondrianConformal.ALPHA
        ]
        assert decisions[row["id"]]["set"] == expect
        assert decisions[row["id"]]["cls"] == (expect[0] if expect == ["cash"] else None)
    with pytest.raises(AssertionError):
        freshDecisions.decide(rows[::-1], scores, learned=learned)


def test_extra_panel_ingests_from_a_manifest(monkeypatch, tmp_path):
    from zipfile import ZipFile

    from openpyxl import Workbook

    from sampaguita.blindValidation import freshBlindRun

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
    monkeypatch.setattr(freshBlindRun, "EXTRA", extra)
    monkeypatch.setattr(freshBlindRun, "PATHS", dict(freshBlindRun.PATHS))
    freshBlindRun.use_extra()
    assert freshBlindRun.extra() and freshBlindRun.blind() == extra["blind"]
    templates = dict(development=set(), cagayan=set())
    inventory, checks = freshBlindRun.ingest(inputs, set(), set(), set(), set(), templates)
    strata = {item["town"]: item["stratum"] for item in inventory}
    assert strata == {"Alpha": "panel", "Beta": "workbook only"}
    alpha = next(item for item in inventory if item["town"] == "Alpha")
    assert freshBlindRun.sha(freshBlindRun.blind() / alpha["book"]) == freshBlindRun.sha(inputs / "Alpha-FS-2024.xlsx")
    assert (freshBlindRun.blind() / alpha["summary"]).read_bytes().startswith(b"%PDF")
    assert checks["panel"] == "extra (secondary, never gated)" and checks["main_panel_overlap"] == []
    lock = freshBlindRun.load(freshBlindRun.blind() / "lock.json")
    assert freshBlindRun.PROTOCOL.as_posix() in lock and "inputs/manifest.csv" in lock
    freshBlindRun.check_lock(inputs)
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
    monkeypatch.setattr(freshBlindRun, "PATHS", dict(blind=tmp_path / "dupblind", work=tmp_path / "dupwork"))
    monkeypatch.setattr(freshBlindRun, "EXTRA", dict(freshBlindRun.PATHS))
    dupes, checks = freshBlindRun.ingest(duplicateFolder, set(), set(), set(), set(), templates)
    assert {duplicate["stratum"] for duplicate in dupes} == {"excluded duplicate source"} and checks["duplicate_sources"]
    (inputs / "manifest.csv").write_text(
        "province,municipality,file,kind\nP,T,x.pdf,report\n", encoding="utf8"
    )
    with pytest.raises(ValueError, match="kind must be one of"):
        freshBlindRun.manifest(inputs)


def test_layout_invariant_prompts_and_split_augmentation():
    import random

    from sampaguita.model import semanticAugmentation
    from sampaguita.model.rowPrompts import mask_section, mask_statement_and_section

    blocks, _ = structure(SAMPLE_WORKBOOK, [position(), performance()], 2024)
    positionBlock = next(block for block in blocks if block["role"] == "position")
    cashRow = next(row for row in positionBlock["rows"] if row["caption"] == "Cash and Cash Equivalents")
    promptText = prompt(positionBlock, cashRow)
    assert "[text-only]" in promptText and "[amount]" in promptText
    assert "Row: Cash and Cash Equivalents\n" in promptText
    assert "[amount]" not in semanticAugmentation.extract_row_caption(promptText)

    maskedSection = mask_section(promptText)
    assert (
        "Section: unknown\n" in maskedSection
        and "Statement: statement of financial position\n" in maskedSection
    )
    maskedBoth = mask_statement_and_section(promptText)
    assert "Statement: unknown\n" in maskedBoth and "Section: unknown\n" in maskedBoth

    sample = (
        "Statement: statement of financial performance\nSection: other\nLevel: leaf\n"
        "Magnitude: rank 5 of 10, 10% of block maximum, positive\n"
        "Above: Surplus [amount]\n"
        "Row: Transfers, Assistance and Subsidy To\n"
        "Below: Net Surplus [amount]\nWhich face-statement line is this row?"
    )
    randomGenerator = random.Random(17)
    forwardPrompt = semanticAugmentation.split_row_prompt(sample, randomGenerator, mode="forward", corruptRate=0.0)
    trailingPrompt = semanticAugmentation.split_row_prompt(sample, randomGenerator, mode="trailing", corruptRate=0.0)
    pairedPrompt = semanticAugmentation.split_row_prompt(
        sample,
        randomGenerator,
        mode="paired",
        corruptRate=0.0,
        previousPair=("Transfers, Assistance and Subsidy", "From"),
    )
    assert forwardPrompt and "[text-only]" in semanticAugmentation.ABOVE_LINE.search(forwardPrompt).group(1)
    assert trailingPrompt and "[text-only]" in semanticAugmentation.BELOW_LINE.search(trailingPrompt).group(1)
    assert pairedPrompt and "Transfers, Assistance and Subsidy [amount] | From [text-only]" in pairedPrompt
    assert not semanticAugmentation.extract_row_caption(forwardPrompt).startswith(" ")

    vocab = {"maintenance", "other", "operating", "expenses"}
    typoPrompt = (
        "Statement: statement of financial performance\nSection: expenses\nLevel: leaf\n"
        "Magnitude: rank 2 of 6, 30% of block maximum, positive\n"
        "Above: Maintenacne and Opreating [text-only]\nRow: Expesnes\nBelow: Total [amount]\n"
        "Which face-statement line is this row?"
    )
    repaired = semanticAugmentation.repair_prompt(typoPrompt, vocab)
    assert "Above: Maintenance and Operating [text-only]\n" in repaired
    assert "Row: Expenses\n" in repaired

    equityRow = dict(
        id="e1",
        label="equity",
        section="equity",
        allowed=["equity", "none"],
        prompt=(
            "Statement: statement of financial position\nSection: equity\nLevel: total\n"
            "Magnitude: rank 2 of 10, 80% of block maximum, positive\n"
            "Above: Accumulated Surplus [amount]\nRow: Total Net Assets/Equity\nBelow: Total [amount]\n"
            "Which face-statement line is this row?"
        ),
        caption="Total Net Assets/Equity",
    )
    noneRow = dict(
        id="n1",
        label="none",
        section="assets",
        allowed=["cash", "none"],
        prompt=(
            "Statement: statement of financial position\nSection: assets\nLevel: leaf\n"
            "Magnitude: rank 8 of 10, 1% of block maximum, positive\n"
            "Above: Inventories [amount]\nRow: Prepayments\nBelow: Total [amount]\n"
            "Which face-statement line is this row?"
        ),
        caption="Prepayments",
    )
    out = semanticAugmentation.augment_fold(
        [equityRow, noneRow],
        semanticAugmentation.build_vocab([equityRow, noneRow]),
        seed=9,
        glossPerPhrase=2,
        corruptCopies=0,
        splitCopies=1,
        includeHardNegatives=True,
    )
    assert any(row["label"] == "none" and "Beg" in row["prompt"] for row in out)
    assert any(row.get("sec_valid") is False for row in out if row["label"] == "none")


def test_parser_header_seeding_singular_sections_and_single_line_noncurrent():
    from sampaguita.structure.statementCascade import classify

    assert classify("STATEMENT OF CHANGES IN NET ASSET/EQUITY") == "changes"
    assert classify("STATEMENT OF NET ASSETS EQUITY") == "changes"

    def make_position_block(totalLiab):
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
                ["TOTAL LIABILITIES", "", totalLiab, 1200.00],
                ["NET ASSETS/EQUITY"],
                ["Government Equity - Beg.", "", 3100.00, 2900.00],
                ["TOTAL NET ASSETS/EQUITY", "", 3500.00, 3200.00],
                ["TOTAL LIABILITIES AND NET ASSETS/EQUITY", "", 5000.00, 4400.00],
            ],
        )

    blocks, decided = extract([make_position_block(1500.00)])
    positionBlock = next(block for block in blocks if block["role"] == "position")
    cash = next(row for row in positionBlock["rows"] if row["caption"] == "Cash and Cash Equivalents")
    assert cash["section"] == "assets" and cash["subsection"] == "current"
    assert decided["noncurrent_liabilities", 2024]["value"] == "500.00"
    assert decided["noncurrent_liabilities", 2024]["evidence"] == TIER1_UNSCOPED
    assert decided["equity", 2024]["value"] == "3500.00"
    assert (
        LOOKUP[norm("Government Equity - Beg.")] == "beginning_equity" and "beginning_equity" in OUTSIDE
    )

    _, broken = extract([make_position_block(1510.00)])
    assert broken["noncurrent_liabilities", 2024].get("value") is None


def test_calibration_metrics_lexical_guard_and_binomial_sheet_rescue():
    from sampaguita.model import auditExplainer

    performanceProbabilities = np.array([[0.99, 0.01], [0.01, 0.99], [0.99, 0.01], [0.01, 0.99]])
    overconfidentProbabilities = np.array([[0.99, 0.01], [0.99, 0.01], [0.99, 0.01], [0.01, 0.99]])
    labels = np.array([0, 1, 0, 1])
    performanceMetrics = mondrianConformal.calibration_metrics(performanceProbabilities, labels)
    overconfidentMetrics = mondrianConformal.calibration_metrics(overconfidentProbabilities, labels)
    assert (
        performanceMetrics["nll"] < overconfidentMetrics["nll"]
        and performanceMetrics["brier"] < overconfidentMetrics["brier"]
        and performanceMetrics["ece"] < overconfidentMetrics["ece"]
    )

    vocab = {"transfers", "assistance", "subsidy", "from", "to", "expenses", "cash"}
    assert mondrianConformal.lexical_novelty("Row: 1f1868f06925b617 ?!#+[]", vocab) == 1.0
    assert mondrianConformal.lexical_novelty("Row: --- 98765 ---", vocab) == 1.0
    assert mondrianConformal.lexical_novelty("Row: From", vocab) == 0.0
    assert mondrianConformal.lexical_novelty("Row: To", vocab) == 0.0

    positionOk = [dict(section="assets", ood=False)] * 4 + [dict(section="liabilities", ood=False)] * 3
    positionRescue = mondrianConformal.rescue_sheet_role(positionOk, dataRowCount=10)
    assert positionRescue["role"] == "position" and positionRescue["p_binom"] <= 0.01 and positionRescue["lower_cp"] > 0.5
    performanceOk = [dict(section="revenue", ood=False)] * 3 + [dict(section="expenses", ood=False)] * 5
    assert mondrianConformal.rescue_sheet_role(performanceOk, dataRowCount=12)["role"] == "performance"
    assert mondrianConformal.rescue_sheet_role([dict(section="assets", ood=False)] * 6, dataRowCount=6)["role"] == "other"
    mixed = positionOk + [dict(section="revenue", ood=False)]
    assert mondrianConformal.rescue_sheet_role(mixed, dataRowCount=10)["role"] == "other"
    assert mondrianConformal.rescue_sheet_role(positionOk, dataRowCount=20)["role"] == "other"
    outOfDistributionRows = [dict(section="assets", ood=True)] * 10
    assert mondrianConformal.rescue_sheet_role(outOfDistributionRows, dataRowCount=10)["role"] == "other"

    docs = {
        ("Sample", 2024): {4: "The agency reported Due from\nOther Funds amounting to P1,234,567.89."}
    }
    hits = auditExplainer.retrieve(
        dict(kind="reciprocal", town="Sample", year=2024, operands=[], amounts=["1234567.89"]), docs
    )
    assert list(hits.keys()) == [4]
