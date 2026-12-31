"""Errors that still balance: is this year's mix of accounts surprising for this town, given its own past?

Each account is written as a log share of its statement. Its change from the town's previous year is compared with the
changes of the other towns in the same account, and then with what the town's other accounts would predict. Scales are
pooled across towns and shrunk, because one town has only a few years. A high score is a reason to look, not proof.
"""

import json
import math
from pathlib import Path

import numpy as np

BASES = {
    "cash": "assets",
    "receivable": "assets",
    "inventories": "assets",
    "ppe": "assets",
    "trust_liabilities": "assets",
    "current_liabilities": "assets",
    "noncurrent_liabilities": "assets",
    "equity": "assets",
    "tax": "revenue",
    "personnel": "revenue",
    "mooe": "revenue",
    "noncash_expenses": "revenue",
    "transfer_in": "revenue",
    "transfer_out": "revenue",
}
ACCOUNTS = tuple(BASES)
OUT = Path("results/answerKey/townHistory.json")
FLOOR = 1e-4
FREEDOM = 4.0


def shares(amounts):
    """Log share of each account in its statement, for one town and year; missing accounts stay empty."""
    out = np.full(len(ACCOUNTS), np.nan)
    for position, account in enumerate(ACCOUNTS):
        value, base = amounts.get(account), amounts.get(BASES[account])
        if value is not None and base:
            out[position] = math.log(max(abs(float(value) / float(base)), FLOOR))
    return out


def change(panel, town, year, amounts):
    """How far a year stands from its neighbours: the year before and, once it is known, the year after.

    A one-time error usually reverses the next year, while real growth stays, so two neighbours tell them apart.
    """
    around = [shares(panel[town, near]) for near in (year - 1, year + 1) if (town, near) in panel]
    if (town, year - 1) not in panel:
        return None
    if len(around) == 1:
        return shares(amounts) - around[0]
    return shares(amounts) - np.where(np.isnan(around[1]), around[0], (around[0] + around[1]) / 2)


def changes(panel, bothSides):
    """(town, year) to its distance from its neighbours, for years with or without a following report."""
    return {
        (town, year): change(panel, town, year, amounts)
        for (town, year), amounts in panel.items()
        if (town, year - 1) in panel and ((town, year + 1) in panel) == bothSides
    }


class History:
    """Robust centre and scale of yearly changes, with the dependence between accounts, learned from other towns."""

    def fit(self, rows):
        values = np.array(list(rows))
        self.centre = np.nanmedian(values, axis=0)
        spread = np.nanmedian(np.abs(values - self.centre), axis=0) * 1.4826
        self.scale = np.sqrt(spread**2 + np.nanmedian(spread) ** 2 * 0.1)
        standard = np.clip(np.nan_to_num((values - self.centre) / self.scale), -4, 4)
        from sklearn.covariance import LedoitWolf

        self.precision = np.linalg.inv(LedoitWolf().fit(standard).covariance_ + np.eye(len(ACCOUNTS)) * 0.05)
        return self

    def surprise(self, change):
        """Per account, the squared surprise given the other accounts, on a heavy-tailed scale."""
        seen = ~np.isnan(change)
        standard = np.nan_to_num((change - self.centre) / self.scale)
        clipped = np.clip(standard, -12, 12)
        conditional = (self.precision @ clipped) / np.sqrt(np.diag(self.precision))
        score = (FREEDOM + 1) * np.log1p(conditional**2 / FREEDOM)
        return np.where(seen, score, 0.0)

    def score(self, change):
        return float(np.sort(self.surprise(change))[-2:].sum())


def held_out_scores(panel, transform=None):
    """Each town-year scored by a model that never saw that town, with the share of clean years that score lower.

    Years with and without a following report have their own model, because their usual distances differ. transform
    may change the amounts of the scored year.
    """
    out = {}
    for bothSides in (True, False):
        clean = changes(panel, bothSides)
        for town in sorted({town for town, _ in clean}):
            model = History().fit(row for (other, _), row in clean.items() if other != town)
            usual = np.sort([model.score(row) for (other, _), row in clean.items() if other != town])
            for year in sorted(year for other, year in clean if other == town):
                amounts = transform(panel[town, year]) if transform else panel[town, year]
                if amounts is None:
                    continue
                distance = change(panel, town, year, amounts)
                surprise = model.surprise(distance)
                order = [position for position in np.argsort(-surprise)[:2] if surprise[position] > 0]
                score = model.score(distance)
                out[town, year] = dict(
                    score=score,
                    rank=float(np.searchsorted(usual, score) / len(usual)),
                    accounts=[ACCOUNTS[position] for position in order],
                    both_sides=bothSides,
                )
    return out


def cagayan_panel():
    """(town, year) to the amounts the rules alone accept in that year's workbook."""
    from sampaguita.accounting.brokenTotals import accepted_amounts
    from sampaguita.structure.workbookPanels import cagayan_books, structure

    panel = {}
    for workbook, sheets in cagayan_books():
        year = workbook["report_year"]
        blocks, _ = structure(workbook, sheets, year)
        amounts = accepted_amounts(workbook, sheets, blocks, year)
        panel[workbook["town"], year] = {account: float(byYear[year]) for account, byYear in amounts.items() if year in byYear}
    return panel


def review():
    records = [
        dict(town=town, year=year, rank=round(item["rank"], 4), accounts=item["accounts"], both_sides=item["both_sides"])
        for (town, year), item in sorted(held_out_scores(cagayan_panel()).items())
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(records, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return records
