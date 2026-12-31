"""Prepare display records for the offline discrepancy browser."""

from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

from sampaguita.core.shared import DATA, SUMMARIES, TRACES, read
from sampaguita.reports.builders import fundCases
from sampaguita.reports.builders.followupNotes import prior_change_note

ACCOUNTS = {
    "assets": "Assets",
    "liabilities": "Liabilities",
    "equity": "Equity",
    "revenue": "Income",
    "expenses": "Expenses",
}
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


def pdf_sources(file, pages):
    if not file or not pages:
        return []
    reportYear = Path(file).parts[1]
    return [
        [f"{reportYear} Summary p. {page}", file, page]
        for page in dict.fromkeys(pages.split(" / "))
        if page
    ]


def revisions():
    rows = read(TRACES / "revisions.csv")
    offsets = defaultdict(list)
    for row in rows:
        if "position offset" in row["checks"]:
            offsets[row["town"], row["year"]].append(row)
    for row in rows:
        fiscalYear = int(row["fiscal_year"])
        delta = Decimal(row["delta"])
        account = ACCOUNTS[row["line"]]
        sources = pdf_sources(row["original_file"], row["original_page"])
        sources += pdf_sources(row["later_file"], row["later_page"])
        if row["citation"]:
            sources += pdf_sources(*row["citation"].rsplit(" p. ", 1))
        direction = "higher" if delta > 0 else "lower"
        observation = f"The {row['year']} report printed a {direction} figure for the same fiscal year."
        for check in row["checks"].split(" | "):
            if check == "position offset":
                revised = offsets[row["town"], row["year"]]
                accounts = " and ".join(ACCOUNTS[revision["line"]].lower() for revision in revised)
                for related in revised:
                    sources += pdf_sources(related["original_file"], related["original_page"])
                    sources += pdf_sources(related["later_file"], related["later_page"])
                action = "raised" if delta > 0 else "lowered"
                if all(Decimal(revision["delta"]) == delta for revision in revised):
                    observation = (
                        f"The {row['year']} report {action} {fiscalYear} {accounts} by the same amount."
                    )
                else:
                    observation = f"The {row['year']} report revised {fiscalYear} {accounts} in opposite directions."
                observation += " Both versions balance."
            elif check:
                observation += " " + RELATIONSHIPS[check]
        yield {
            "town": row["town"],
            "year": fiscalYear,
            "kind": "Revision",
            "title": "Revised " + account,
            "status": row["cause"].title(),
            "amount": str(abs(delta)),
            "figures": [
                [f"{fiscalYear} Original", row["original"]],
                [f"{row['year']} Reprint", row["reprint"]],
                ["Signed Change", row["delta"]],
            ],
            "proven": observation,
            "reason": row["lead"],
            "open": "The summaries do not identify the entry or decision behind this revision.",
            "sources": sources,
        }


def printed_changes():
    for row in read(SUMMARIES / "change_traces.csv"):
        year = int(row["year"])
        sources = pdf_sources(row["file"], row["page"])
        facts = ["The printed change differs from the current figure minus the previous figure."]
        facts.append(prior_change_note(row))
        sources += pdf_sources(row["previous_file"], row["previous_page"])
        sources += pdf_sources(row["next_file"], row["next_page"])
        if row["outcome"] == "revision still conflicts":
            gap = abs(Decimal(row["remaining"]))
            facts.append(f"The {year + 1} reprint still leaves a gap of ₱{gap:,.2f}.")
        else:
            facts.append(
                {
                    "amount repeated": f"The {year + 1} report kept the {year} amount unchanged.",
                    "revision reconciles": f"The {year + 1} reprint makes the original calculation balance.",
                    "reading held": "The next comparative could not be read reliably.",
                    "no following report": "No later report is available.",
                }[row["outcome"]]
            )
        figures = [
            [f"FY {year} Amount", row["current"]],
            [f"FY {year - 1} Amount", row["prior"]],
            ["Calculated Change", row["computed"]],
            ["Printed Change", row["change"]],
        ]
        if row["reprint"] and row["outcome"].startswith("revision"):
            figures.append([f"{year + 1} Reprint of {year}", row["reprint"]])
        yield {
            "town": row["town"],
            "year": year,
            "kind": "Printed Change",
            "title": "Change in " + ACCOUNTS[row["line"]],
            "amount": str(abs(Decimal(row["residual"]))),
            "status": "Unresolved",
            "figures": figures,
            "proven": " ".join(facts),
            "reason": "",
            "open": "The figures alone cannot establish which input or calculation caused the mismatch.",
            "sources": sources,
        }


def balances():
    for row in read(SUMMARIES / "balance_traces.csv"):
        year = int(row["year"])
        firstGap = row["first_residual"] and Decimal(row["first_residual"])
        side = "first" if firstGap else "later"
        gap = Decimal(row[side + "_residual"])
        relation = "exceed" if gap > 0 else "fall short of"
        report = year if firstGap else year + 1
        fact = f"In the {report} report, assets for {year} {relation} liabilities plus equity."
        outcome = {
            "later balanced": f"The {year + 1} comparative balances.",
            "same figures repeated": f"The {year + 1} report repeats all three figures.",
            "no original report": f"The {year} report is unavailable.",
            "no following report": "No later report is available.",
            "new comparative mismatch": f"The original {year} statement balanced.",
        }[row["outcome"]]
        if row["first_reading"] == "visual supplement":
            fact += " A figure was checked visually."
        yield {
            "town": row["town"],
            "year": year,
            "kind": "Balance",
            "title": "Balance Gap",
            "amount": str(abs(gap)),
            "status": "Unresolved",
            "figures": [
                [ACCOUNTS[key], row[side + "_" + key]] for key in ("assets", "liabilities", "equity")
            ],
            "proven": fact + " " + outcome,
            "reason": "",
            "open": "The imbalance does not identify which account caused it.",
            "sources": pdf_sources(row["first_file"], row["first_pages"])
            + pdf_sources(row["later_file"], row["later_pages"]),
        }


def source_link(label, file, page):
    if file.startswith("https://"):
        return [label, file]
    path = DATA / file
    if not path.resolve().is_relative_to(DATA.resolve()) or not path.is_file():
        raise ValueError(f"Invalid evidence path: {file}")
    url = "../" + quote(path.as_posix())
    return [label, url + (f"#page={int(page)}" if page else "")]


def findings():
    cases = [*fundCases.cases(), *printed_changes(), *balances(), *revisions()]
    order = ["Fund Transfer", "Net Income", "Printed Change", "Balance", "Revision"]
    for case in cases:
        uniqueSources = dict.fromkeys(tuple(source) for source in case["sources"])
        case["sources"] = [source_link(*source) for source in uniqueSources]
    return sorted(
        cases, key=lambda row: (-row["year"], order.index(row["kind"]), row["town"], row["title"])
    )

