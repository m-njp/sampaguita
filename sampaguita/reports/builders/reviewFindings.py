"""Every finding of the Discrepancy Review, as one list of records with the same fields."""

import csv
import json
from collections import defaultdict
from decimal import Decimal
from urllib.parse import quote

from sampaguita.core.shared import RESULTS
from sampaguita.model.auditExplainer import discrepancies
from sampaguita.reports.builders import brokenTotalCards, panelReading
from sampaguita.reports.builders.findingRecords import findings as recorded_findings
from sampaguita.reports.builders.findingWording import (
    anomaly_formula,
    check_sentence,
    check_title,
    describe_anomaly,
    operand_label,
    ratio_check,
    restatement_pair,
)

CENT = Decimal("0.01")
SHOWN_RATIOS = 12
REGION_ONE = "Region I (Unsupervised)"
ORDER_NOTE = (
    "The PDF heading does not confirm which column is which year. The columns were matched to the workbook by amount."
)
RECIPROCAL_LABELS = ("Due from Other Funds", "Due to Other Funds", "Residual Imbalance")
RESERVE_LABELS = ("DRRMF Residual", "General Fund Transfer to DRRMF", "Trust Fund DRRMF Closing Balance")


def from_dashboard(href):
    return href if href.startswith(("http://", "https://")) else "../" + href


def summary_files():
    """The Executive Summary of every Cagayan town and year, as a link from the dashboard."""
    with open("data/towns/finances/documents.csv", encoding="utf-8-sig", newline="") as stream:
        return {
            (row["town"], int(row["fiscal_year"])): "../../data/towns/" + quote(row["file"].replace("\\", "/"))
            for row in csv.DictReader(stream)
        }


def check_cells():
    """Workbook cells each consolidated interfund and DRRMF check read, as source links keyed by check id."""
    cells = {}
    for kind, ledgerName in (("reciprocal", "reciprocal"), ("drrmf", "drrmf_workbook")):
        for line in (RESULTS / "sourceLedgers" / f"{ledgerName}.jsonl").read_text(encoding="utf8").splitlines():
            row = json.loads(line)
            if row.get("fund", "CONSOLIDATED") != "CONSOLIDATED":
                continue
            links = cells.setdefault(f"{kind}|{row['town']}|{row['year']}", [])
            for reading in row["evidence"]:
                link = [
                    f"FS Workbook ({reading['sheet']} {reading['cell']})",
                    "../../data/towns/" + quote(reading["file"].replace("\\", "/")),
                ]
                if reading["state"] == "READ" and link not in links:
                    links.append(link)
    return cells


def matched(record):
    return [link for link in record["links"] if link.get("matched")]


def reviewed_findings(checks):
    """Findings a person recorded, with COA's own explanation where a page names the same amount."""
    explained = {}
    for record in checks:
        if matched(record):
            explained.setdefault((record["town"], int(record["year"])), record)
    for finding in recorded_findings():
        finding = dict(finding, region="Cagayan")
        finding["sources"] = [[label, from_dashboard(href)] for label, href in finding["sources"]]
        record = explained.get((finding["town"], int(finding["year"])))
        if record and finding["status"] == "Unresolved":
            link = matched(record)[0]
            quoted = f"COA {record['year']} p. {link['page']}: {link['cause']}"
            finding["reason"] = f"{finding['reason']} {quoted}" if finding["reason"] else quoted
        yield finding


def ratio_figures(operands, accounts, year):
    """(figures, main amount) of an unusual ratio. For a restated account the main amount is the change."""

    def value(operand):
        return accounts.get(operand, {}).get("value")

    pair = restatement_pair(operands)
    if pair and all(value(operand) not in (None, "") for operand in pair):
        original, restated = (Decimal(str(value(operand))).quantize(CENT) for operand in pair)
        account = operand_label(pair[0].removeprefix("original_"), short=True)
        figures = [
            [f"{year - 1} {account} as First Reported", str(original)],
            [f"{year - 1} {account} as Restated in {year}", str(restated)],
            ["Restatement Difference", str(restated - original)],
        ]
        return figures, str(abs(restated - original))
    figures = [
        [operand_label(operand), str(Decimal(str(value(operand))).quantize(CENT))]
        for operand in operands[:3]
        if value(operand) not in (None, "")
    ]
    return figures, str(abs(Decimal(figures[0][1]))) if figures else None


def check_figures(kind, discrepancy):
    """(figures, main amount) of a workbook check."""
    amounts = [Decimal(str(amount)).quantize(CENT) for amount in discrepancy.get("amounts", []) if amount not in (None, "")]
    labels, shown = [f"Workbook Amount {position}" for position in (1, 2, 3)], amounts[:3]
    if kind == "reciprocal" and len(amounts) >= 3:
        labels, shown = RECIPROCAL_LABELS, [amounts[1], amounts[2], amounts[0]]
    elif kind == "drrmf":
        labels, shown = RESERVE_LABELS[-len(amounts) :] if len(amounts) in (2, 3) else RESERVE_LABELS[-1:], amounts
    figures = [[label, str(amount)] for label, amount in zip(labels, shown, strict=False)]
    return figures, str(abs(amounts[0])) if amounts else None


def page_links(record, summary):
    """Each cited page once, pages that name the amount first."""
    links = sorted(record["links"], key=lambda link: not link.get("matched"))
    pages = dict.fromkeys(link["page"] for link in links) if summary else ()
    return [[f"{record['year']} Summary p. {page}", f"{summary}#page={page}"] for page in pages]


def workbook_checks(checks):
    """Checks inside the Cagayan workbooks. A ratio that says the same as a check is told once, with the check."""
    known = {discrepancy["id"]: discrepancy for discrepancy in discrepancies()}
    accounts = {row["id"]: row.get("accounts") or {} for row in panelReading.cagayan_ledger()}
    summaries, cells = summary_files(), check_cells()
    byPlace = {(record["town"], int(record["year"]), record["kind"]): record["id"] for record in checks if record["kind"] != "anomaly"}
    sameAs, folded = defaultdict(list), set()
    for record in checks:
        if record["kind"] == "anomaly":
            formula = anomaly_formula(known.get(record["id"], {}))
            check = byPlace.get((record["town"], int(record["year"]), ratio_check(formula)))
            if check:
                sameAs[check].append(record["id"])
                folded.add(record["id"])
    for record in checks:
        if record["id"] in folded:
            continue
        town, year = record["town"], int(record["year"])
        discrepancy, cited = known.get(record["id"], {}), matched(record)
        if record["kind"] == "anomaly":
            figures, amount = ratio_figures(
                discrepancy.get("accounts") or [], accounts.get(record["id"].split("|", 1)[1], {}), year
            )
            title, proven = describe_anomaly(discrepancy)
            proven += " Ranked unusual among Cagayan municipalities; a lead, not proof of error."
            kind = "Cagayan Anomaly"
        else:
            figures, amount = check_figures(record["kind"], discrepancy)
            proven = check_sentence(record["discrepancy"])
            title, kind = check_title(record["kind"], proven), "Workbook Check"
            for ident in sameAs[record["id"]]:
                proven += " The anomaly ranking flags the same accounts: " + describe_anomaly(known.get(ident, {}))[1]
        yield dict(
            region="Cagayan",
            town=town,
            year=year,
            kind=kind,
            title=title,
            status="Inferred" if cited else "Unresolved",
            amount=amount,
            figures=figures,
            proven=proven,
            reason=" ".join(f'Summary p. {link["page"]}: "{link["quote"][:220]}"' for link in cited[:2]),
            open=(
                "A COA page cites the same amount; confirm the entry in the full Annual Audit Report."
                if cited
                else "No COA page cites this amount. Check the full Annual Audit Report and the fund ledgers."
            ),
            sources=cells.get(record["id"], []) + page_links(record, summaries.get((town, year), "")),
        )


def difference_finding(gap, isExplained):
    line, place = gap["line"].title(), f"{gap['sheet']} {gap['cell']}"
    figures = [
        [f"FS Workbook ({gap['cell']})", gap["workbook"]],
        [f"COA Summary PDF (p. {gap['page']})", gap["pdf"]],
    ]
    sources = [[f"FS Workbook ({place})", gap["book_href"]]]
    if isExplained:
        kind, title = "Region I Transfer", f"Transfer in PDF {line}"
        figures.append([f"{gap['transfer_cls'].replace('_', ' ').title()} ({gap['transfer_cell']})", gap["transfer_val"]])
        proven = (
            f"PDF {line} exceeds Workbook {line} by ₱{Decimal(gap['abs_diff']):,.2f}, "
            f"matching transfer cell {gap['transfer_cell']} (₱{Decimal(gap['transfer_val']):,.2f}) to the centavo."
        )
        advice = "Presentation difference reconciled to the centavo."
        if gap["transfer_cell"]:
            sources.append([f"Transfer Cell ({gap['transfer_sheet']} {gap['transfer_cell']})", gap["book_href"]])
    else:
        kind, title = "Region I PDF Gap", f"Workbook vs PDF {line}"
        figures.append(["PDF Minus Workbook", gap["diff"]])
        proven = (
            f"Workbook cell {gap['sheet']}!{gap['cell']} (₱{Decimal(gap['workbook']):,.2f}) disagrees with "
            f"Executive Summary p. {gap['page']} (₱{Decimal(gap['pdf']):,.2f}) by ₱{Decimal(gap['diff']):+,.2f}. "
            "Balance sheet differences satisfy Assets = Liabilities + Equity to the centavo."
        )
        advice = "Inspect prior-period restatement notes to identify the adjustment."
    if gap["pdf_href"]:
        sources.append([f"{panelReading.YEAR} Summary p. {gap['page']}", gap["pdf_href"]])
    return dict(
        region=REGION_ONE,
        town=f"{gap['town']} ({gap['province']})",
        year=gap["year"],
        kind=kind,
        title=title,
        status="Explained" if isExplained else "Unresolved",
        amount=gap["abs_diff"],
        figures=figures,
        proven=proven,
        reason=ORDER_NOTE if gap["order_inferred"] else "",
        open=advice,
        sources=sources,
    )


def ratio_finding(town):
    top, accounts, year = town["top"][0], town["accounts"], town["year"]
    account = top["account"].replace("_", " ").title()
    amount = accounts.get(top["account"]) or accounts.get("assets") or "0.00"
    figures, sources = [[account, amount]], [["FS Workbook", town["book_href"]]]
    if "revenue" in accounts and "prior_revenue" in accounts:
        figures += [[f"FY {year} Revenue", accounts["revenue"]], [f"FY {year - 1} Revenue", accounts["prior_revenue"]]]
    if town["pdf_href"]:
        sources.append([f"{year} Summary PDF", town["pdf_href"]])
    return dict(
        region=REGION_ONE,
        town=f"{town['town']} ({town['province']})",
        year=year,
        kind="Region I Anomaly",
        title=f"Unusual {account} Ratio",
        status="Unresolved",
        amount=amount,
        figures=figures,
        proven=(
            f"{account} ratio {top['actual']:+.4f} against a Cagayan median of "
            f"{top['expected']:+.4f} (z {top['signed_z']:+.1f}, p {town['p']:.3f}). A lead, not proof of error."
        ),
        reason="",
        open="Check workbook schedules and Executive Summary notes for operational context.",
        sources=sources,
    )


def all_findings(panel):
    checks = panelReading.load(panelReading.DEV / "explanations.json")["records"]
    return [
        *reviewed_findings(checks),
        *workbook_checks(checks),
        *(difference_finding(gap, False) for gap in panel["unresolved"]),
        *(difference_finding(gap, True) for gap in panel["explained"]),
        *(ratio_finding(town) for town in panel["ratios"][:SHOWN_RATIOS]),
        *brokenTotalCards.cards(),
    ]
