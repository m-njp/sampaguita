import unicodedata
from decimal import Decimal

from sampaguita.accounting.accountSolver import TOLERANCE
from sampaguita.core.shared import RESULTS, read

POSITION = RESULTS / "publishedSummaries" / "summary_position.csv"
ACCOUNTS = {"assets": "Total Assets", "liabilities": "Total Liabilities", "equity": "Net Assets/Equity"}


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
            yield dict(caption=caption, own=own, later=again, difference=_difference(again, own))


def town_years(reports, confirmed):
    saved = {(row["town"], int(row["year"]), row["side"]): {account: row[account] for account in ACCOUNTS} for row in read(POSITION)}
    towns = {}
    for (town, year, side), figures in sorted(saved.items()):
        if side != "current":
            continue
        figures = {account: value or confirmed.get((town, year), {}).get(account) for account, value in figures.items()}
        entry = dict(year=year, **figures, gap=_gap(figures), report=reports[town, year])
        entry["changes"] = list(_changes(figures, saved.get((town, year + 1, "prior"), {})))
        towns.setdefault(town, []).append(entry)
    return towns
