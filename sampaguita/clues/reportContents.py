"""The figures as the clues read them: named lines, one amount per slot, and the size of each town."""

from collections import defaultdict

from sampaguita.clues import matchingFigures
from sampaguita.facts import figureStore, wordingLinks

SMALLEST_GAP = 100_000.0
SMALLEST_TOWN = 5_000_000.0
REVENUE = ("total revenue", "total revenues", "total income")


class Contents:
    """Everything learned from a set of figures. Figures of a new workbook can be added to the known ones."""

    def __init__(self, figures):
        self.figures = figures
        names = wordingLinks.join(figures)
        self.rename(names)
        self.reports = matchingFigures.reports(figures)
        self.habits = matchingFigures.habits(self.reports)
        self.bridges = matchingFigures.bridges(self.reports, self.habits)
        if self.bridges:
            self.rename({label: self.bridges.get((label[0], name), name) for label, name in names.items()} | self.bridges)
            self.reports = matchingFigures.reports(figures)
            self.habits = matchingFigures.habits(self.reports)
        self.families = families(self.habits)

    def rename(self, names):
        self.names = names
        for figure in self.figures:
            figure["name"] = names.get((figure["statement"], figure["line"]), figure["line"])

    def family(self, statement, name):
        """The same quantity on every statement has one family, for example the cash of the balance sheet and of the cash flow."""
        return self.families.get((statement, name), (statement, name))

    def size(self, report):
        """Yearly revenue, or total assets: the measure of how large a gap is for this town."""
        slots = self.reports.get(report, {})
        for wanted in ("revenue", "assets"):
            amounts = [
                abs(figure["amount"])
                for (statement, name, fund, measure, age), printed in slots.items()
                if measure == "amount" and age == 0
                for figure in printed
                if (wanted == "revenue" and statement == "performance" and name in REVENUE)
                or (wanted == "assets" and statement == "position" and name == "total assets")
            ]
            if max(amounts, default=0.0) >= SMALLEST_TOWN:
                return max(amounts)
        return None


def families(known):
    """Lines of different statements joined by their habits, named after the line most statements share."""
    groups = {}
    for first, second in known:
        if first[-1] != second[-1]:
            continue
        one, other = groups.get(first[:2], {first[:2]}), groups.get(second[:2], {second[:2]})
        if one is not other:
            merged = one | other
            for line in merged:
                groups[line] = merged
    order = {"position": 0, "performance": 1}
    return {line: min(group, key=lambda member: (order.get(member[0], 2), member)) for line, group in groups.items()}


def figures_of(path=figureStore.STORE):
    out = []
    for figure in figureStore.load(path):
        figure["amount"] = float(figure["amount"])
        out.append(figure)
    return out


def place_of(figure):
    return dict(
        file=figure["file"],
        sheet=figure["sheet"],
        cell=figure["cell"],
        statement=figure["statement"],
        fund=figure["fund"],
        measure=figure["measure"],
        year=figure["year"],
        report_year=figure["report_year"],
        name=figure["name"],
        caption=figure["caption"],
        amount=figure["amount"],
    )


def clue(kind, report, statement, name, gap, printed, **details):
    province, town, year = report
    return dict(kind=kind, province=province, town=town, year=year, statement=statement, name=name, gap=gap, printed=printed, **details)


def by_sheet(figures):
    out = defaultdict(list)
    for figure in figures:
        out[figure["sheet_id"]].append(figure)
    return out
