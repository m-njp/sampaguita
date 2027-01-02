from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

from sampaguita.core.shared import DATA, SUMMARIES, TRACES, read
from sampaguita.reports.builders import fundCases
from sampaguita.reports.builders.followupNotes import prior_change_note

ACCOUNTS = {"assets": "Assets", "liabilities": "Liabilities", "equity": "Equity", "revenue": "Income", "expenses": "Expenses"}
ORDER = ("Fund Transfer", "Net Income", "Printed Change", "Balance", "Revision")
RELATIONSHIPS = {
    "balance restored": "The later balance sheet adds up.",
    "imbalance introduced": "The later comparison no longer balances.",
    "net unchanged": "Income and expenses moved by the same amount.",
    "original explicitly zero": "The original report printed zero.",
    "matches two-year-old original": "The reprint matches a figure from the year before.",
    "original equity duplicates assets": "The original equity figure exactly matched assets.",
    "earlier change reconciles": "The revised amount fits the earlier printed change.",
    "equity change equals change in implied net": "The equity revision equals the change in income less expenses.",
    "comparative net conflict": "The comparative column also shows a gap between printed net income and income less expenses.",
}
CHANGE_OUTCOMES = {
    "amount repeated": "The {after} report kept the {year} amount unchanged.",
    "revision reconciles": "The {after} reprint makes the original calculation balance.",
    "revision still conflicts": "The {after} reprint still leaves a gap of ₱{gap:,.2f}.",
    "reading held": "The next comparative could not be read reliably.",
    "no following report": "No later report is available.",
}
BALANCE_OUTCOMES = {
    "later balanced": "The {after} comparative balances.",
    "same figures repeated": "The {after} report repeats all three figures.",
    "no original report": "The {year} report is unavailable.",
    "no following report": "No later report is available.",
    "new comparative mismatch": "The original {year} statement balanced.",
}


def pdf_sources(file, pages):
    if not file or not pages:
        return []
    return [[f"{Path(file).parts[1]} Summary p. {page}", file, page] for page in dict.fromkeys(pages.split(" / ")) if page]


def both_reports(row):
    return pdf_sources(row["original_file"], row["original_page"]) + pdf_sources(row["later_file"], row["later_page"])


def offset_sentence(row, revised):
    accounts = " and ".join(ACCOUNTS[revision["line"]].lower() for revision in revised)
    if all(Decimal(revision["delta"]) == Decimal(row["delta"]) for revision in revised):
        action = "raised" if Decimal(row["delta"]) > 0 else "lowered"
        return f"The {row['year']} report {action} {row['fiscal_year']} {accounts} by the same amount. Both versions balance."
    return f"The {row['year']} report revised {row['fiscal_year']} {accounts} in opposite directions. Both versions balance."


def revisions():
    rows = read(TRACES / "revisions.csv")
    offsets = defaultdict(list)
    for row in rows:
        if "position offset" in row["checks"]:
            offsets[row["town"], row["year"]].append(row)
    for row in rows:
        delta = Decimal(row["delta"])
        sources = both_reports(row) + (pdf_sources(*row["citation"].rsplit(" p. ", 1)) if row["citation"] else [])
        observation = f"The {row['year']} report printed a {'higher' if delta > 0 else 'lower'} figure for the same fiscal year."
        for check in filter(None, row["checks"].split(" | ")):
            if check == "position offset":
                revised = offsets[row["town"], row["year"]]
                sources += [source for related in revised for source in both_reports(related)]
                observation = offset_sentence(row, revised)
            else:
                observation += " " + RELATIONSHIPS[check]
        yield dict(
            town=row["town"],
            year=int(row["fiscal_year"]),
            kind="Revision",
            title="Revised " + ACCOUNTS[row["line"]],
            status=row["cause"].title(),
            amount=str(abs(delta)),
            figures=[
                [f"{row['fiscal_year']} Original", row["original"]],
                [f"{row['year']} Reprint", row["reprint"]],
                ["Signed Change", row["delta"]],
            ],
            proven=observation,
            reason=row["lead"],
            open="The summaries do not identify the entry or decision behind this revision.",
            sources=sources,
        )


def printed_changes():
    for row in read(SUMMARIES / "change_traces.csv"):
        year = int(row["year"])
        outcome = CHANGE_OUTCOMES[row["outcome"]].format(year=year, after=year + 1, gap=abs(Decimal(row["remaining"] or 0)))
        figures = [
            [f"FY {year} Amount", row["current"]],
            [f"FY {year - 1} Amount", row["prior"]],
            ["Calculated Change", row["computed"]],
            ["Printed Change", row["change"]],
        ]
        if row["reprint"] and row["outcome"].startswith("revision"):
            figures.append([f"{year + 1} Reprint of {year}", row["reprint"]])
        yield dict(
            town=row["town"],
            year=year,
            kind="Printed Change",
            title="Change in " + ACCOUNTS[row["line"]],
            amount=str(abs(Decimal(row["residual"]))),
            status="Unresolved",
            figures=figures,
            proven=f"The printed change differs from the current figure minus the previous figure. {prior_change_note(row)} {outcome}",
            reason="",
            open="The figures alone cannot establish which input or calculation caused the mismatch.",
            sources=[source for name in ("", "previous_", "next_") for source in pdf_sources(row[name + "file"], row[name + "page"])],
        )


def balances():
    for row in read(SUMMARIES / "balance_traces.csv"):
        year = int(row["year"])
        isFirst = bool(row["first_residual"] and Decimal(row["first_residual"]))
        side = "first" if isFirst else "later"
        gap = Decimal(row[side + "_residual"])
        fact = f"In the {year if isFirst else year + 1} report, assets for {year} {'exceed' if gap > 0 else 'fall short of'} liabilities plus equity."
        if row["first_reading"] == "visual supplement":
            fact += " A figure was checked visually."
        yield dict(
            town=row["town"],
            year=year,
            kind="Balance",
            title="Balance Gap",
            amount=str(abs(gap)),
            status="Unresolved",
            figures=[[ACCOUNTS[key], row[f"{side}_{key}"]] for key in ("assets", "liabilities", "equity")],
            proven=fact + " " + BALANCE_OUTCOMES[row["outcome"]].format(year=year, after=year + 1),
            reason="",
            open="The imbalance does not identify which account caused it.",
            sources=pdf_sources(row["first_file"], row["first_pages"]) + pdf_sources(row["later_file"], row["later_pages"]),
        )


def source_link(label, file, page):
    if file.startswith("https://"):
        return [label, file]
    path = DATA / file
    if not path.resolve().is_relative_to(DATA.resolve()) or not path.is_file():
        raise ValueError(f"Invalid evidence path: {file}")
    return [label, "../" + quote(path.as_posix()) + (f"#page={int(page)}" if page else "")]


def findings():
    cases = [*fundCases.cases(), *printed_changes(), *balances(), *revisions()]
    for case in cases:
        case["sources"] = [source_link(*source) for source in dict.fromkeys(map(tuple, case["sources"]))]
    return sorted(cases, key=lambda row: (-row["year"], ORDER.index(row["kind"]), row["town"], row["title"]))
