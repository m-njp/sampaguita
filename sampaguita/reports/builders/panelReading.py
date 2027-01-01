"""What the reports say about a panel of workbooks: differences from the summaries, unusual ratios and unknown captions."""

import json
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

import numpy as np

from sampaguita.discovery import anomalyRanking
from sampaguita.discovery.ratioSchema import ratios
from sampaguita.discovery.unknownCaptions import unknown_rows
from sampaguita.reports.builders.pageFrame import OUT
from sampaguita.structure.workbookPanels import development_books, group, structure

DEV = OUT / "development"
PANEL = Path("results/regionOnePanel")
YEAR = 2024
PESO = Decimal("1.00")
SEED = 20261216
COMPARED = ("assets", "liabilities", "equity", "revenue", "expenses")
TRANSFERS = {"revenue": "transfer_in", "expenses": "transfer_out"}
RATIO_NAMES = {
    "assets": "assets",
    "liabilities": "liabilities",
    "equity": "equity",
    "current_assets": "current_assets",
    "cash": "cash",
    "inventories": "inventory",
    "ppe": "ppe",
    "current_liabilities": "current_liabilities",
    "revenue": "revenue",
    "expense": "expenses",
    "tax": "tax",
    "personnel": "personnel",
    "mooe": "mooe",
    "financial_expenses": "finance",
    "noncash_expenses": "noncash",
    "transfer_in": "transfer_in",
    "transfer_out": "transfer_out",
    "surplus": "surplus",
}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def cagayan_ledger():
    return [json.loads(line) for line in Path("results/anomalyRanking/ledger.jsonl").read_text(encoding="utf8").splitlines()]


def panel_members():
    """Towns with a workbook, and where their two files are."""
    members = []
    for member in sorted(load(PANEL / "inventory.json"), key=lambda member: str(member["id"])):
        if member.get("book"):
            links = {
                f"{name}_href": "../regionOnePanel/" + quote(member[field].replace("\\", "/")) if member.get(field) else ""
                for name, field in (("book", "book"), ("pdf", "summary"))
            }
            members.append(dict(id=str(member["id"]), town=member["town"], province=member["province"], **links))
    return members


def in_order(workbook, pair):
    """The two amounts of the summary in the workbook's order (this year, last year), and whether that order was inferred."""
    printed = Decimal(str(pair["left"])), Decimal(str(pair["right"]))
    straight, swapped = (
        sum(abs(own - other) for own, other in zip(workbook, order, strict=True)) for order in (printed, printed[::-1])
    )
    side = "left" if straight <= swapped else "right"
    return printed if side == "left" else printed[::-1], pair.get("printed") != side


def transfer_of(wide, ident, line, year):
    """The transfer that could explain a difference on this line, as the fields of a record."""
    name = TRANSFERS.get(line)
    found = wide.get(f"{ident}/{name}/{year}", {}) if name else {}
    return dict(
        transfer_cls=name,
        transfer_val=str(Decimal(str(found["value"]))) if found.get("value") is not None else None,
        transfer_cell=found.get("cell", ""),
        transfer_sheet=found.get("sheet", ""),
    )


def summary_differences(members, wide):
    """(figures checked, differences a transfer explains, differences left open), the largest first."""
    answers = load(DEV / "predictions" / "v25p.json")
    pairs = {(str(row["town"]), row["line"]): row for row in load(PANEL / "pdf.json")}
    checked, explained, unresolved = 0, [], []
    for member in members:
        for line in COMPARED:
            pair = pairs.get((member["id"], line)) or pairs.get((member["town"], line)) or {}
            if pair.get("unit") != "PHP assumed" or pair.get("extraction") != "pair":
                continue
            found = [answers.get(f"{member['id']}/{line}/{year}", {}) for year in (YEAR, YEAR - 1)]
            if not all(answer.get("value") for answer in found) or not pair.get("left") or not pair.get("right"):
                continue
            checked += 2
            workbook = [Decimal(str(answer["value"])) for answer in found]
            printed, isInferred = in_order(workbook, pair)
            page = str(pair.get("page") or "")
            for year, answer, own, other in zip((YEAR, YEAR - 1), found, workbook, printed, strict=True):
                gap = other - own
                if abs(gap) <= PESO:
                    continue
                transfer = transfer_of(wide, member["id"], line, year)
                amount = transfer["transfer_val"]
                isExplained = amount is not None and abs(abs(gap) - abs(Decimal(amount))) <= PESO
                (explained if isExplained else unresolved).append(
                    dict(
                        province=member["province"],
                        town=member["town"],
                        year=year,
                        line=line,
                        workbook=str(own),
                        pdf=str(other),
                        diff=str(gap),
                        abs_diff=str(abs(gap)),
                        cell=answer.get("cell", ""),
                        sheet=answer.get("sheet", ""),
                        page=page,
                        book_href=member["book_href"],
                        pdf_href=f"{member['pdf_href']}#page={page}" if member["pdf_href"] and page else member["pdf_href"],
                        order_inferred=isInferred,
                        **transfer,
                    )
                )
    for records in (explained, unresolved):
        records.sort(key=lambda record: Decimal(record["abs_diff"]), reverse=True)
    return checked, explained, unresolved


def ratio_accounts(ident, wide):
    """The accounts the ratios need, for this year and the year before."""
    accounts = {}
    for name, ratioName in RATIO_NAMES.items():
        for year, prefix in ((YEAR, ""), (YEAR - 1, "prior_")):
            value = wide.get(f"{ident}/{name}/{year}", {}).get("value")
            if value is not None:
                accounts[prefix + ratioName] = Decimal(str(value))
    if "revenue" in accounts and "expenses" in accounts:
        accounts["operating_surplus"] = accounts["revenue"] - accounts["expenses"]
    return accounts


def unusual_ratios(members, wide):
    """Towns by how far their ratios are from Cagayan's, the most unusual first."""
    reference = [row for row in cagayan_ledger() if anomalyRanking.usable(row)]
    towns = []
    for member in members:
        accounts = ratio_accounts(member["id"], wide)
        values = ratios(accounts)
        towns.append(
            dict(
                member,
                year=YEAR,
                values=[float(value) if value is not None else np.nan for value in values],
                mask=[value is not None for value in values],
                accounts={name: str(amount) for name, amount in accounts.items()},
            )
        )
    measured = anomalyRanking.matrix(towns)
    isUsed = np.isfinite(measured).sum(0) >= 3

    def only_used(values):
        return np.where(isUsed[None, :], values, np.nan)

    def scores(model, values):
        return anomalyRanking.score(model, only_used(values))[0][anomalyRanking.FULL]

    calibration, foldScores = [], []
    for fold, parts in anomalyRanking.partitions(reference):
        model = anomalyRanking.fit(only_used(anomalyRanking.matrix(parts["fit"])), seed=SEED + fold)
        calibration.append(scores(model, anomalyRanking.matrix(parts["cal"])))
        foldScores.append(scores(model, measured))
    wholeModel = anomalyRanking.fit(only_used(anomalyRanking.matrix(reference)), seed=SEED)
    _, reasons = anomalyRanking.score(wholeModel, only_used(measured), explain=True)
    chances = anomalyRanking.conformal(np.concatenate(calibration), np.mean(foldScores, axis=0))
    return [
        dict(towns[position], p=round(float(chances[position]), 5), top=reasons[position])
        for position in np.argsort(chances).tolist()
    ]


def unknown_captions():
    decisions = load("artifacts/model/decisions_v25p.json")
    rows = []
    for ident, (member, sheets, _) in development_books().items():
        rows += unknown_rows(structure(member, sheets, YEAR)[0], decisions, ident, group(member))
    return rows


def read_panel():
    members = panel_members()
    wide = load(DEV / "predictions" / "v25p_expanded.json")
    checked, explained, unresolved = summary_differences(members, wide)
    return dict(checked=checked, explained=explained, unresolved=unresolved, ratios=unusual_ratios(members, wide))
