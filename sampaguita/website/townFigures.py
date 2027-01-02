import json
import re
import unicodedata
from decimal import Decimal

from sampaguita.accounting.accountSolver import TOLERANCE
from sampaguita.core.shared import ARCHIVE, RESULTS, read

POSITION = RESULTS / "publishedSummaries" / "summary_position.csv"
PRINTED = ARCHIVE / "evidence.csv"
GAPS = RESULTS / "summaryGaps" / "gaps.json"
ACCOUNTS = {"assets": "Total Assets", "liabilities": "Total Liabilities", "equity": "Net Assets/Equity"}
PERFORMANCE = {"revenue": "Total Revenue", "expenses": "Total Expenses"}


def web_name(text):
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower().replace(" ", "-")


def _difference(later, own):
    return f"{Decimal(later) - Decimal(own):.2f}"


def _gap(figures):
    if not all(figures.values()):
        return None
    gap = Decimal(figures["liabilities"]) + Decimal(figures["equity"]) - Decimal(figures["assets"])
    return f"{gap if abs(gap) > TOLERANCE else 0:.2f}"


def _changes(figures, later):
    for account, caption in ACCOUNTS.items():
        own, again = figures[account], later.get(account)
        if own and again and abs(Decimal(again) - Decimal(own)) > TOLERANCE:
            yield dict(caption=caption, own=own, later=again, difference=_difference(again, own), transfersOnly=False)


def _holds(printed, workbook, terms):
    left = Decimal(printed) - Decimal(workbook)
    if abs(left) <= TOLERANCE:
        return True
    transfers = terms and all(re.search("transfer|subsidy", term["caption"], re.IGNORECASE) for term in terms)
    return bool(transfers) and abs(left - sum(term["sign"] * Decimal(str(term["amount"])) for term in terms)) <= TOLERANCE


def transfers_only(own, later, workbooks, ownTerms, laterTerms):
    return any(_holds(own, workbook, ownTerms) and _holds(later, workbook, laterTerms) for workbook in workbooks if workbook)


def performance_changes():
    printed = {(row["town"], int(row["year"]), row["line"]): row for row in read(PRINTED) if row["line"] in PERFORMANCE}
    gaps = json.loads(GAPS.read_text(encoding="utf8"))
    terms = {(gap["town"], gap["reportYear"], gap["side"], gap["line"]): gap["terms"] for gap in gaps}
    changes = {}
    for (town, year, line), row in printed.items():
        again = printed.get((town, year + 1, line))
        if not again or not row["current"] or not again["prior"] or abs(Decimal(again["prior"]) - Decimal(row["current"])) <= TOLERANCE:
            continue
        own, later = row["current"], again["prior"]
        ownTerms, laterTerms = terms.get((town, year, "current", line), []), terms.get((town, year + 1, "prior", line), [])
        counted = transfers_only(own, later, (row["book_current"], again["book_prior"]), ownTerms, laterTerms)
        change = dict(caption=PERFORMANCE[line], own=own, later=later, difference=_difference(later, own), transfersOnly=counted)
        changes.setdefault((town, year), {})[line] = change
    return {key: [found[line] for line in PERFORMANCE if line in found] for key, found in changes.items()}


def town_years(reports, confirmed):
    saved = {(row["town"], int(row["year"]), row["side"]): {account: row[account] for account in ACCOUNTS} for row in read(POSITION)}
    performance = performance_changes()
    towns = {}
    for (town, year, side), figures in sorted(saved.items()):
        if side != "current":
            continue
        figures = {account: value or confirmed.get((town, year), {}).get(account) for account, value in figures.items()}
        entry = dict(year=year, **figures, gap=_gap(figures), report=reports[town, year])
        entry["changes"] = [*_changes(figures, saved.get((town, year + 1, "prior"), {})), *performance.get((town, year), [])]
        towns.setdefault(town, []).append(entry)
    return towns
