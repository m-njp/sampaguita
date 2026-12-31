"""Offline HTML dashboard and blueprint documentation builder for Sampaguita 2.5P."""

import csv
import json
import re
from decimal import Decimal
from html import escape as escapeHtml
from pathlib import Path
from string import Template
from urllib.parse import quote

import numpy as np

from sampaguita.core.shared import RESULTS
from sampaguita.discovery import anomalyRanking
from sampaguita.discovery.ratioSchema import SCHEMA, ratios
from sampaguita.discovery.unknownCaptions import cluster, unknown_rows
from sampaguita.model.auditExplainer import discrepancies as loadDiscrepancies
from sampaguita.reports.builders import (
    brokenTotalCards,
    municipalityProfile,
    questionPage,
    studyPages,
)
from sampaguita.reports.builders.branding import asset, report_page, screen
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
from sampaguita.structure.workbookPanels import development_books, group, structure

OUT = RESULTS / "dashboard"
DEV = OUT / "development"

MENU_GROUPS = (
    (
        "Review",
        (
            ("index.html", "Discrepancy Review", "M9 12l2 2 4-4m6 2a9 9 0 1 1-18 0 9 9 0 0 1 18 0"),
            (
                "Profile.html",
                "Municipality Profile",
                "M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0M12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5",
            ),
        ),
    ),
    (
        "Findings",
        (
            ("Extraction.html", "Extraction Results", "M3 4h18v16H3zM3 9h18m-9 0v11M3 14h18"),
            ("Explanations.html", "Audit Explanations", "M6 3h8l5 5v13H5V3zM14 3v6h5M9 13h6m-6 4h4"),
            ("Anomalies.html", "Cagayan Anomalies", "M12 2 2 20h20L12 2zm0 7v5m0 3v.1"),
            ("Region1-Unsupervised.html", "Region I Unsupervised", "M12 2a10 10 0 1 0 10 10M12 6v6l4 2"),
        ),
    ),
    (
        "Model",
        (
            ("Proofs.html", "Model Proofs", "M3 4v16h18M7 15l4-5 3 3 6-8"),
            ("Teach.html", "Teach Sampaguita", "M4 5h16v11H9l-5 4zM8 9h8m-8 3h5"),
            (
                "Gates.html",
                "Gates and Freeze",
                "M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0M6.5 10l2.5 2.5 4.5-5",
            ),
        ),
    ),
    (
        "Project",
        (
            ("Architecture.html", "System Blueprint", "M4 4h16v16H4zM4 10h16M10 10v10M15 4v6"),
            ("Runbook.html", "Operations Runbook", "M4 6h16M4 12h16M4 18h10"),
        ),
    ),
)


EXTRA_CSS = """
.gate-pass,.better{color:var(--mint);font-weight:700}
.gate-fail,.worse{color:var(--gold);font-weight:700}
.gate-pending,.gate-note{color:var(--violet);font-weight:700}
.worse-row td{background:color-mix(in srgb,var(--gold) 12%,transparent)}
.best-row td{background:color-mix(in srgb,var(--mint) 10%,transparent);font-weight:600}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
article table{width:100%;border-collapse:collapse}
article th,article td{padding:9px 12px;vertical-align:top}
.bp-frame{border:1px solid var(--line);border-radius:4px;padding:18px;margin:16px 0 24px;background-color:var(--surface);background-image:linear-gradient(to right,color-mix(in srgb,var(--line) 42%,transparent) 1px,transparent 1px),linear-gradient(to bottom,color-mix(in srgb,var(--line) 42%,transparent) 1px,transparent 1px);background-size:24px 24px;overflow-x:auto}
.bp-svg{display:block;width:100%;min-width:780px;height:auto}
.bp-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:14px;margin:16px 0 24px}
.bp-card{border:1px solid var(--line);border-radius:4px;padding:14px 16px;background:var(--surface)}
.bp-card-head{display:flex;justify-content:space-between;align-items:baseline;gap:8px;border-bottom:1px solid var(--line);padding-bottom:8px;margin-bottom:10px}
.bp-stage{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.76rem;color:var(--mint);font-weight:700;text-transform:uppercase;letter-spacing:.06em}
.bp-mod{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.75rem;color:var(--muted)}
.bp-card h3{margin:0 0 10px;font-size:1.02rem}
.bp-dl{display:grid;gap:8px;margin:0}
.bp-dl dt{font-size:.74rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:700}
.bp-dl dd{margin:2px 0 0;font-size:.89rem;line-height:1.45}
.bp-badge{display:inline-block;padding:2px 7px;border-radius:3px;border:1px solid var(--line);font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.76rem;margin:2px 4px 2px 0}
"""


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def _clean_text(text):
    text = text.replace(" \u00b7 ", ", ")
    text = text.replace("\u00b7", ", ")
    text = text.replace("Benjamini\u2013Hochberg", "Benjamini-Hochberg")
    text = text.replace(" \u2014 ", ": ")
    text = text.replace("\u2014", "N/A")
    text = re.sub(r"(\d)\u2013(\d)", r"\1 to \2", text)
    text = re.sub(r"\b([A-Z]\d?)\u2013([A-Z]\d?)\b", r"\1 to \2", text)
    text = text.replace("\u2013", "-")
    text = re.sub(r"\.\s*,\s*", ". ", text)
    text = re.sub(r"\s+,", ",", text)
    text = re.sub(r",\s*,", ",", text)
    return text


_NUM_CELL_RE = re.compile(r"^(?:<b>)?[+\-\u2212]?₱?[\d,]+(?:\.\d+)?(?:\s*/\s*[\d,]+|%| pp)?(?:</b>)?$")


def _align_numeric_cells(html):

    def _repl(match):
        inner = match.group(1).strip()
        plain = re.sub(r"<[^>]+>", "", inner).strip()
        if plain and (_NUM_CELL_RE.match(plain) or plain == "N/A"):
            return f'<td class="num">{match.group(1)}</td>'
        return match.group(0)

    return re.sub(r"<td>([^<]*(?:<(?!/td)[^>]*>[^<]*)*)</td>", _repl, html)


def _table(head, rows, numberColumns=(), classes=None):
    out = ["<div><table><thead><tr>"]
    for columnPosition, header in enumerate(head):
        cls = ' class="num"' if columnPosition in numberColumns else ""
        out.append(f"<th{cls}>{header}</th>")
    out.append("</tr></thead><tbody>")
    for rowPosition, row in enumerate(rows):
        rcls = f' class="{classes[rowPosition]}"' if classes and classes[rowPosition] else ""
        cells = []
        for columnPosition, value in enumerate(row):
            cls = ' class="num"' if columnPosition in numberColumns else ""
            cells.append(f"<td{cls}>{value}</td>")
        out.append(f"<tr{rcls}>" + "".join(cells) + "</tr>")
    return "".join(out) + "</tbody></table></div>"


def relative_from_dashboard(href):
    if href.startswith(("http://", "https://")):
        return href
    return "../" + href


def _icon(path):
    return f'<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="{path}"/></svg>'


def _controls(currentHref):
    """Header controls shared by every page: Reading Guide (index only) and the grouped Reports menu."""
    groups = "".join(
        f"<section><h2>{escapeHtml(group)}</h2>"
        + "".join(
            f'<a href="{href}"{' aria-current="page"' if href == currentHref else ""}>{_icon(icon)}{escapeHtml(label)}</a>'
            for href, label, icon in links
        )
        + "</section>"
        for group, links in MENU_GROUPS
    )
    guide = (
        '<button class="guide" id="guide-open" aria-label="Reading guide">'
        '<svg><use href="#i-guide"/></svg><span>Reading Guide</span></button>'
        if currentHref == "index.html"
        else ""
    )
    return (
        '<div class="controls">'
        + guide
        + '<details class="reports"><summary>'
        + _icon("M3 19V5q0-1 1-1h6l2 3h8q1 0 1 1v3M3 19l2-8h17l-2 8Z")
        + "<span>Reports</span>"
        + '<svg class="icon chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>'
        + f'</summary><nav aria-label="Research reports">{groups}</nav></details></div>'
    )


def _write_page(href, page):
    """Add the shared header, styles and script to a finished page, then save it under results/dashboard."""
    controls = _controls(href)
    page, replaced = re.subn(
        r'<a class="back" id="back".*?</a>', lambda _: controls, page, count=1, flags=re.S
    )
    if not replaced:
        page = page.replace("<!--controls-->", controls, 1)
    page = page.replace("</style>", asset("dashboard.css") + "</style>", 1)
    page = page.replace("</body>", f"<script>{asset('dashboard.js')}</script></body>", 1)
    (OUT / href).write_text(page, encoding="utf8")


def _finish(page, isStudy=True):
    if isStudy:
        page = page.replace('id="back" href="../index.html"', 'id="back" href="index.html"', 1)
    page = page.replace("</style>", EXTRA_CSS + "</style>", 1)
    return _clean_text(page)


def _cagayan_pdf_index():
    out = {}
    with open("data/towns/finances/documents.csv", encoding="utf-8-sig", newline="") as documentStream:
        for row in csv.DictReader(documentStream):
            out[(row["town"], int(row["fiscal_year"]))] = "../../data/towns/" + quote(
                row["file"].replace("\\", "/")
            )
    return out


def compute_region1_unsupervised():
    inventory = {str(member["id"]): member for member in _load("results/regionOnePanel/inventory.json")}
    modelPredictions = _load(DEV / "predictions" / "v25p.json")
    wide = _load(DEV / "predictions" / "v25p_expanded.json")
    pdfList = _load("results/regionOnePanel/pdf.json")
    pdfMap = {(str(pdfRow["town"]), pdfRow["line"]): pdfRow for pdfRow in pdfList}

    explained, unresolved = [], []
    checkedPairs = 0
    for ident, member in sorted(inventory.items()):
        if not member.get("book"):
            continue
        bookHref = "../regionOnePanel/" + quote(member["book"].replace("\\", "/"))
        pdfHref = (
            ("../regionOnePanel/" + quote(member["summary"].replace("\\", "/")))
            if member.get("summary")
            else ""
        )
        for line in ("assets", "liabilities", "equity", "revenue", "expenses"):
            pdfPair = pdfMap.get((ident, line)) or pdfMap.get((member["town"], line))
            if (
                not pdfPair
                or pdfPair.get("unit") != "PHP assumed"
                or pdfPair.get("extraction") != "pair"
            ):
                continue
            workbookCurrent = modelPredictions.get(f"{ident}/{line}/2024", {}).get("value")
            workbookPrior = modelPredictions.get(f"{ident}/{line}/2023", {}).get("value")
            if (
                not workbookCurrent
                or not workbookPrior
                or not pdfPair.get("left")
                or not pdfPair.get("right")
            ):
                continue
            checkedPairs += 2
            dw24, dw23 = Decimal(str(workbookCurrent)), Decimal(str(workbookPrior))
            leftValue, rightValue = Decimal(str(pdfPair["left"])), Decimal(str(pdfPair["right"]))
            straightError = abs(dw24 - leftValue) + abs(dw23 - rightValue)
            swappedError = abs(dw24 - rightValue) + abs(dw23 - leftValue)
            if min(straightError, swappedError) <= Decimal("1.00"):
                continue
            pdfCurrent, pdfPrior = (
                (leftValue, rightValue) if straightError <= swappedError else (rightValue, leftValue)
            )
            matchedSide = "left" if straightError <= swappedError else "right"
            orderInferred = pdfPair.get("printed") != matchedSide
            for year, workbookValue, pdfValue in ((2024, dw24, pdfCurrent), (2023, dw23, pdfPrior)):
                diff = pdfValue - workbookValue
                if abs(diff) <= Decimal("1.00"):
                    continue
                pred = modelPredictions[f"{ident}/{line}/{year}"]
                transferClass = (
                    "transfer_in"
                    if line == "revenue"
                    else ("transfer_out" if line == "expenses" else None)
                )
                transferRecord = wide.get(f"{ident}/{transferClass}/{year}", {}) if transferClass else {}
                transferValue = (
                    Decimal(str(transferRecord["value"]))
                    if transferRecord.get("value") is not None
                    else None
                )
                matched = transferValue is not None and abs(abs(diff) - abs(transferValue)) <= Decimal(
                    "1.00"
                )
                record = dict(
                    id=ident,
                    province=member["province"],
                    town=member["town"],
                    year=year,
                    line=line,
                    workbook=str(workbookValue),
                    pdf=str(pdfValue),
                    diff=str(diff),
                    abs_diff=str(abs(diff)),
                    cell=pred.get("cell", ""),
                    sheet=pred.get("sheet", ""),
                    page=str(pdfPair.get("page", "")),
                    book_href=bookHref,
                    pdf_href=f"{pdfHref}#page={pdfPair['page']}"
                    if pdfHref and pdfPair.get("page")
                    else pdfHref,
                    transfer_cls=transferClass,
                    transfer_val=str(transferValue) if transferValue is not None else None,
                    transfer_cell=transferRecord.get("cell", ""),
                    transfer_sheet=transferRecord.get("sheet", ""),
                    explained=matched,
                    order_inferred=orderInferred,
                )
                (explained if matched else unresolved).append(record)

    cagayanRows = [
        json.loads(line) for line in open("results/anomalyRanking/ledger.jsonl", encoding="utf8")
    ]
    cagayanUsable = [cagayanRow for cagayanRow in cagayanRows if anomalyRanking.usable(cagayanRow)]
    classMap = {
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
    regionOneItems = []
    for ident, member in sorted(inventory.items()):
        if not member.get("book"):
            continue
        accounts = {}
        for wcls, tname in classMap.items():
            currentValue = wide.get(f"{ident}/{wcls}/2024", {}).get("value")
            priorValue = wide.get(f"{ident}/{wcls}/2023", {}).get("value")
            if currentValue is not None:
                accounts[tname] = Decimal(str(currentValue))
            if priorValue is not None:
                accounts["prior_" + tname] = Decimal(str(priorValue))
        if "revenue" in accounts and "expenses" in accounts:
            accounts["operating_surplus"] = accounts["revenue"] - accounts["expenses"]
        feats = ratios(accounts)
        regionOneItems.append(
            dict(
                id=ident,
                province=member["province"],
                town=member["town"],
                year=2024,
                book_href="../regionOnePanel/" + quote(member["book"].replace("\\", "/")),
                pdf_href=("../regionOnePanel/" + quote(member["summary"].replace("\\", "/")))
                if member.get("summary")
                else "",
                values=[float(feature) if feature is not None else np.nan for feature in feats],
                mask=[feature is not None for feature in feats],
                accounts={account: str(amount) for account, amount in accounts.items()},
            )
        )

    regionOneMatrix = anomalyRanking.matrix(regionOneItems)
    active = np.isfinite(regionOneMatrix).sum(0) >= 3

    def _mask(values):
        return np.where(active[None, :], values, np.nan)

    calibrationScores, regionOneFoldScores = [], []
    for fold, parts in anomalyRanking.partitions(cagayanUsable):
        foldModel = anomalyRanking.fit(_mask(anomalyRanking.matrix(parts["fit"])), seed=20261216 + fold)
        calibrationScores.append(
            anomalyRanking.score(foldModel, _mask(anomalyRanking.matrix(parts["cal"])))[0][
                anomalyRanking.FULL
            ]
        )
        regionOneFoldScores.append(
            anomalyRanking.score(foldModel, _mask(regionOneMatrix))[0][anomalyRanking.FULL]
        )
    referenceCalibration = np.concatenate(calibrationScores)
    fullModel = anomalyRanking.fit(_mask(anomalyRanking.matrix(cagayanUsable)), seed=20261216)
    _, regionOneExplanations = anomalyRanking.score(fullModel, _mask(regionOneMatrix), explain=True)
    regionOneScores = np.mean(regionOneFoldScores, axis=0)
    pvals = anomalyRanking.conformal(referenceCalibration, regionOneScores)
    qvals = anomalyRanking.benjamini_hochberg(pvals)
    ranked = []
    for itemIndex in np.argsort(pvals).tolist():
        regionOneItem = regionOneItems[itemIndex]
        ranked.append(
            dict(
                id=regionOneItem["id"],
                province=regionOneItem["province"],
                town=regionOneItem["town"],
                year=regionOneItem["year"],
                score=round(float(regionOneScores[itemIndex]), 4),
                p=round(float(pvals[itemIndex]), 5),
                q=round(float(qvals[itemIndex]), 4),
                top=regionOneExplanations[itemIndex],
                accounts=regionOneItem["accounts"],
                book_href=regionOneItem["book_href"],
                pdf_href=regionOneItem["pdf_href"],
            )
        )

    decisions = _load("artifacts/model/decisions_v25p.json")
    urows = []
    for ident, (member, sheets, _) in development_books().items():
        blocks, _ = structure(member, sheets, 2024)
        urows += unknown_rows(blocks, decisions, ident, group(member))
    unknownReport = cluster(urows)

    return dict(
        checked_pdf_slots=checkedPairs,
        cagayan_reference_rows=len(cagayanUsable),
        aligned_ratio_features=int(active.sum()),
        total_schema_features=len(SCHEMA),
        explained_transfers=sorted(
            explained, key=lambda difference: Decimal(difference["abs_diff"]), reverse=True
        ),
        unresolved_pdf_diffs=sorted(
            unresolved, key=lambda difference: Decimal(difference["abs_diff"]), reverse=True
        ),
        ranked_anomalies=ranked,
        unknown=unknownReport,
        unknown_rows=urows,
    )


def build_architecture_page():
    return _finish(report_page("System Architecture Blueprint", asset("architecture.html")))


def build_region1_unsupervised_page(regionOne):
    explainedTransfers = regionOne["explained_transfers"]
    unres = regionOne["unresolved_pdf_diffs"]
    ranked = regionOne["ranked_anomalies"]

    intro = (
        f"<p>{regionOne['checked_pdf_slots']} workbook figures checked against the Executive Summaries: "
        f"{len(explainedTransfers)} differences explained by a transfer to the centavo, {len(unres)} unresolved. "
        "The anomaly model is fitted on Cagayan only; Region I is scored, never trained on.</p>"
    )

    unresRows = [
        [
            f"<b>{escapeHtml(unresolved['town'])}</b> ({escapeHtml(unresolved['province'])})",
            str(unresolved["year"]),
            escapeHtml(unresolved["line"].title()),
            f"₱{Decimal(unresolved['workbook']):,.2f}",
            f"₱{Decimal(unresolved['pdf']):,.2f}",
            f'<span class="worse">₱{Decimal(unresolved["diff"]):+,.2f}</span>',
            f'<a href="{escapeHtml(unresolved["pdf_href"])}" target="_blank" rel="noopener">PDF p. {escapeHtml(unresolved["page"])}</a>, '
            f'<a href="{escapeHtml(unresolved["book_href"])}" target="_blank" rel="noopener">Workbook {escapeHtml(unresolved["cell"])}</a>',
        ]
        for unresolved in unres
    ]

    anomCards = []
    for rank, item in enumerate(ranked, 1):
        top = item["top"]
        topCandidate = top[0]
        provTag = re.sub(r"[^a-z0-9]+", "_", item["province"].lower())
        drivers = "".join(
            f"<li><b>{escapeHtml(detail['account'].replace('_', ' ').title())}</b>: {detail['actual']:+.4f} against a Cagayan "
            f"median of {detail['expected']:+.4f} (z {detail['signed_z']:+.1f})</li>"
            for detail in top
        )
        sourceLinks = (
            f'<a href="{escapeHtml(item["book_href"])}" target="_blank" rel="noopener">FS Workbook</a>'
        )
        if item["pdf_href"]:
            sourceLinks += f', <a href="{escapeHtml(item["pdf_href"])}" target="_blank" rel="noopener">Executive Summary PDF</a>'
        anomCards.append(
            f'<details data-tags="{provTag} {escapeHtml(topCandidate["account"])}"><summary>'
            f"<b>{rank:02d} {escapeHtml(item['town'])}, {escapeHtml(item['province'])} {item['year']}</b> "
            f"{escapeHtml(topCandidate['account'].replace('_', ' ').title())} <small>p {item['p']:.3f}</small></summary>"
            f"<ul>{drivers}</ul><p>Sources: {sourceLinks}</p></details>"
        )

    explainedRows = [
        [
            f"{escapeHtml(transfer['town'])} ({escapeHtml(transfer['province'])})",
            str(transfer["year"]),
            escapeHtml(transfer["line"].title()),
            f"₱{Decimal(transfer['workbook']):,.2f}",
            f"₱{Decimal(transfer['pdf']):,.2f}",
            f"₱{Decimal(transfer['diff']):+,.2f}",
            f"{escapeHtml(transfer['transfer_cls'].replace('_', ' ').title())} ({escapeHtml(transfer['transfer_cell'])})",
        ]
        for transfer in explainedTransfers
    ]

    unknownRows = [
        [
            escapeHtml(unknownRow["text"]),
            escapeHtml(unknownRow["role"].title()),
            escapeHtml((unknownRow.get("section") or "Unknown").title()),
            escapeHtml(unknownRow["group"]),
            escapeHtml((unknownRow.get("top") or "N/A").replace("_", " ").title()),
        ]
        for unknownRow in regionOne["unknown_rows"]
    ]

    body = "".join(
        [
            intro,
            "<h2>Unresolved Differences</h2>",
            _table(
                ["Municipality", "FY", "Account", "Workbook", "Summary PDF", "Difference", "Sources"],
                unresRows,
                numberColumns=(1, 3, 4, 5),
            ),
            "<h2>Statistical Leads</h2>",
            '<div class="filters" data-unit="municipality">'
            '<input type="search" placeholder="Search municipality, province, or ratio" aria-label="Search Region I leads">'
            '<select aria-label="Province"><option value="">All Provinces</option>'
            '<option value="ilocos_norte">Ilocos Norte</option><option value="ilocos_sur">Ilocos Sur</option>'
            '<option value="la_union">La Union</option><option value="pangasinan">Pangasinan</option>'
            '</select><output aria-live="polite"></output></div>',
            *anomCards,
            "<h2>Explained by Transfers</h2>",
            _table(
                [
                    "Municipality",
                    "FY",
                    "Account",
                    "Workbook",
                    "Summary PDF",
                    "Difference",
                    "Matching Transfer",
                ],
                explainedRows,
                numberColumns=(1, 3, 4, 5),
            ),
            "<h2>Unknown Captions</h2>",
            _table(["Caption", "Statement", "Section", "Municipality", "Top Class"], unknownRows),
        ]
    )
    return _finish(report_page("Region I Unsupervised Findings", body))


def _check_workbook_cells():
    """Workbook cells each consolidated interfund and DRRMF check read, as source links keyed by check id."""
    cells = {}
    for kind, ledgerName in (("reciprocal", "reciprocal"), ("drrmf", "drrmf_workbook")):
        for line in open(RESULTS / "sourceLedgers" / f"{ledgerName}.jsonl", encoding="utf8"):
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


ORDER_NOTE = (
    "The PDF heading does not confirm which column is which year. The columns were matched to the workbook by amount."
)


def _restatement_figures(operands, accounts, year, cent):
    """[first reported, restated, difference] for a restatement lead, or None when either value is missing."""
    pair = restatement_pair(operands)
    if not pair or any(accounts.get(operand, {}).get("value") in (None, "") for operand in pair):
        return None
    original, restated = (Decimal(str(accounts[operand]["value"])).quantize(cent) for operand in pair)
    account = operand_label(pair[0].removeprefix("original_"), short=True)
    return [
        [f"{year - 1} {account} as First Reported", str(original)],
        [f"{year - 1} {account} as Restated in {year}", str(restated)],
        ["Restatement Difference", str(restated - original)],
    ]


def build_unified_findings(regionOne):
    cent = Decimal("0.01")
    pdfDocuments = _cagayan_pdf_index()
    checkCells = _check_workbook_cells()
    expl = _load(DEV / "explanations.json")
    discById = {discrepancy["id"]: discrepancy for discrepancy in loadDiscrepancies()}
    cagayanLedger = {
        row["id"]: row
        for row in (
            json.loads(line) for line in open("results/anomalyRanking/ledger.jsonl", encoding="utf8")
        )
    }
    explanationsByType = {}
    for record in expl["records"]:
        matchedLinks = [link for link in record["links"] if link.get("matched")]
        if matchedLinks:
            explanationsByType.setdefault((record["town"], int(record["year"])), []).append(
                dict(record, links=matchedLinks)
            )

    records = []

    for item in recorded_findings():
        finding = dict(item)
        finding["region"] = "Cagayan"
        finding["sources"] = [
            [label, relative_from_dashboard(href)] for label, href in finding["sources"]
        ]
        extraLinks = explanationsByType.get((finding["town"], int(finding["year"])), [])
        if extraLinks and finding["status"] == "Unresolved":
            quotes = [
                f"COA {extraLink['year']} p. {link['page']}: {link['cause']}"
                for extraLink in extraLinks[:1]
                for link in extraLink["links"][:1]
            ]
            if quotes:
                finding["reason"] = (finding["reason"] + " " if finding["reason"] else "") + quotes[0]
        records.append(finding)

    checksByPlace = {
        (record["town"], int(record["year"]), record["kind"]): record
        for record in expl["records"]
        if record["kind"] != "anomaly"
    }
    foldedAnomalies = {}
    for record in expl["records"]:
        if record["kind"] != "anomaly":
            continue
        sameCheck = checksByPlace.get(
            (
                record["town"],
                int(record["year"]),
                ratio_check(anomaly_formula(discById.get(record["id"], {}))),
            )
        )
        if sameCheck:
            foldedAnomalies.setdefault(sameCheck["id"], []).append(record)
    foldedIds = {folded["id"] for records in foldedAnomalies.values() for folded in records}

    for record in expl["records"]:
        town, year = record["town"], int(record["year"])
        if record["id"] in foldedIds:
            continue
        pdfBase = pdfDocuments.get((town, year), "")
        sourceDiscrepancy = discById.get(record["id"], {})
        rawAmts = [
            Decimal(str(amount)).quantize(cent)
            for amount in sourceDiscrepancy.get("amounts", [])
            if amount not in (None, "")
        ]
        figs = []
        if record["kind"] == "reciprocal" and len(rawAmts) >= 3:
            figs = [
                ["Due from Other Funds", str(rawAmts[1])],
                ["Due to Other Funds", str(rawAmts[2])],
                ["Residual Imbalance", str(rawAmts[0])],
            ]
            topAmount = str(abs(rawAmts[0]))
        elif record["kind"] == "drrmf" and rawAmts:
            labels = (
                ["DRRMF Residual", "General Fund Transfer to DRRMF", "Trust Fund DRRMF Closing Balance"]
                if len(rawAmts) == 3
                else (
                    ["General Fund Transfer to DRRMF", "Trust Fund DRRMF Closing Balance"]
                    if len(rawAmts) == 2
                    else ["Trust Fund DRRMF Closing Balance"]
                )
            )
            figs = [[label, str(rawAmount)] for label, rawAmount in zip(labels, rawAmts, strict=False)]
            topAmount = str(abs(rawAmts[0]))
        elif record["kind"] == "anomaly":
            linkId = record["id"].split("|", 1)[1]
            accs = (cagayanLedger.get(linkId) or {}).get("accounts") or {}
            operands = sourceDiscrepancy.get("accounts") or []
            restated = _restatement_figures(operands, accs, year, cent)
            if restated:
                figs = restated
                topAmount = str(abs(Decimal(restated[-1][1])))
            else:
                for operand in operands[:3]:
                    if operand in accs and accs[operand].get("value") not in (None, ""):
                        figs.append(
                            [
                                operand_label(operand),
                                str(Decimal(str(accs[operand]["value"])).quantize(cent)),
                            ]
                        )
                topAmount = str(abs(Decimal(figs[0][1]))) if figs else None
        else:
            figs = [
                [f"Workbook Amount {position + 1}", str(rawAmount)]
                for position, rawAmount in enumerate(rawAmts[:3])
            ]
            topAmount = str(abs(rawAmts[0])) if rawAmts else None

        matchedLinks = [link for link in record["links"] if link.get("matched")]
        sources = []
        seenPages = set()
        for link in matchedLinks + [link for link in record["links"] if not link.get("matched")]:
            pageNumber = link["page"]
            if pdfBase and pageNumber not in seenPages:
                seenPages.add(pageNumber)
                sources.append([f"{year} Summary p. {pageNumber}", f"{pdfBase}#page={pageNumber}"])
        sources = checkCells.get(record["id"], []) + sources
        reason = " ".join(
            f'Summary p. {link["page"]}: "{link["quote"][:220]}"' for link in matchedLinks[:2]
        )
        proven = check_sentence(record["discrepancy"])
        if record["kind"] == "anomaly":
            title, proven = describe_anomaly(sourceDiscrepancy)
            proven += " Ranked unusual among Cagayan municipalities; a lead, not proof of error."
            kind = "Cagayan Anomaly"
        else:
            title, kind = check_title(record["kind"], proven), "Workbook Check"
            for folded in foldedAnomalies.get(record["id"], []):
                proven += (
                    " The anomaly ranking flags the same accounts: "
                    + describe_anomaly(discById.get(folded["id"], {}))[1]
                )
        records.append(
            dict(
                region="Cagayan",
                town=town,
                year=year,
                kind=kind,
                title=title,
                status="Inferred" if matchedLinks else "Unresolved",
                amount=topAmount,
                figures=figs,
                proven=proven,
                reason=reason,
                open=(
                    "A COA page cites the same amount; confirm the entry in the full Annual Audit Report."
                    if matchedLinks
                    else "No COA page cites this amount. Check the full Annual Audit Report and the fund ledgers."
                ),
                sources=sources,
            )
        )

    for unresolvedDifference in regionOne["unresolved_pdf_diffs"]:
        sources = [
            [
                f"FS Workbook ({unresolvedDifference['sheet']} {unresolvedDifference['cell']})",
                unresolvedDifference["book_href"],
            ]
        ]
        if unresolvedDifference["pdf_href"]:
            sources.append(
                [f"2024 Summary p. {unresolvedDifference['page']}", unresolvedDifference["pdf_href"]]
            )
        records.append(
            dict(
                region="Region I (Unsupervised)",
                town=f"{unresolvedDifference['town']} ({unresolvedDifference['province']})",
                year=unresolvedDifference["year"],
                kind="Region I PDF Gap",
                title=f"Workbook vs PDF {unresolvedDifference['line'].title()}",
                status="Unresolved",
                amount=unresolvedDifference["abs_diff"],
                figures=[
                    [f"FS Workbook ({unresolvedDifference['cell']})", unresolvedDifference["workbook"]],
                    [
                        f"COA Summary PDF (p. {unresolvedDifference['page']})",
                        unresolvedDifference["pdf"],
                    ],
                    ["PDF Minus Workbook", unresolvedDifference["diff"]],
                ],
                proven=(
                    f"Workbook cell {unresolvedDifference['sheet']}!{unresolvedDifference['cell']} (₱{Decimal(unresolvedDifference['workbook']):,.2f}) disagrees with "
                    f"Executive Summary p. {unresolvedDifference['page']} (₱{Decimal(unresolvedDifference['pdf']):,.2f}) by ₱{Decimal(unresolvedDifference['diff']):+,.2f}. "
                    "Balance sheet differences satisfy Assets = Liabilities + Equity to the centavo."
                ),
                reason=ORDER_NOTE if unresolvedDifference["order_inferred"] else "",
                open="Inspect prior-period restatement notes to identify the adjustment.",
                sources=sources,
            )
        )

    for unresolvedDifference in regionOne["explained_transfers"]:
        sources = [
            [
                f"FS Workbook ({unresolvedDifference['sheet']} {unresolvedDifference['cell']})",
                unresolvedDifference["book_href"],
            ]
        ]
        if unresolvedDifference["transfer_cell"]:
            sources.append(
                [
                    f"Transfer Cell ({unresolvedDifference['transfer_sheet']} {unresolvedDifference['transfer_cell']})",
                    unresolvedDifference["book_href"],
                ]
            )
        if unresolvedDifference["pdf_href"]:
            sources.append(
                [f"2024 Summary p. {unresolvedDifference['page']}", unresolvedDifference["pdf_href"]]
            )
        records.append(
            dict(
                region="Region I (Unsupervised)",
                town=f"{unresolvedDifference['town']} ({unresolvedDifference['province']})",
                year=unresolvedDifference["year"],
                kind="Region I Transfer",
                title=f"Transfer in PDF {unresolvedDifference['line'].title()}",
                status="Explained",
                amount=unresolvedDifference["abs_diff"],
                figures=[
                    [f"FS Workbook ({unresolvedDifference['cell']})", unresolvedDifference["workbook"]],
                    [
                        f"COA Summary PDF (p. {unresolvedDifference['page']})",
                        unresolvedDifference["pdf"],
                    ],
                    [
                        f"{unresolvedDifference['transfer_cls'].replace('_', ' ').title()} ({unresolvedDifference['transfer_cell']})",
                        unresolvedDifference["transfer_val"],
                    ],
                ],
                proven=(
                    f"PDF {unresolvedDifference['line'].title()} exceeds Workbook {unresolvedDifference['line'].title()} by ₱{Decimal(unresolvedDifference['abs_diff']):,.2f}, "
                    f"matching transfer cell {unresolvedDifference['transfer_cell']} (₱{Decimal(unresolvedDifference['transfer_val']):,.2f}) to the centavo."
                ),
                reason=ORDER_NOTE if unresolvedDifference["order_inferred"] else "",
                open="Presentation difference reconciled to the centavo.",
                sources=sources,
            )
        )

    for rank, finding in enumerate(regionOne["ranked_anomalies"][:12], 1):
        topCandidate = finding["top"][0]
        sources = [["FS Workbook", finding["book_href"]]]
        if finding["pdf_href"]:
            sources.append(["2024 Summary PDF", finding["pdf_href"]])
        amount = (
            finding["accounts"].get(topCandidate["account"])
            or finding["accounts"].get("assets")
            or "0.00"
        )
        figs = [[topCandidate["account"].replace("_", " ").title(), amount]]
        if "revenue" in finding["accounts"] and "prior_revenue" in finding["accounts"]:
            figs.append(["FY 2024 Revenue", finding["accounts"]["revenue"]])
            figs.append(["FY 2023 Revenue", finding["accounts"]["prior_revenue"]])
        records.append(
            dict(
                region="Region I (Unsupervised)",
                town=f"{finding['town']} ({finding['province']})",
                year=finding["year"],
                kind="Region I Anomaly",
                title=f"Unusual {topCandidate['account'].replace('_', ' ').title()} Ratio",
                status="Unresolved",
                amount=amount,
                figures=figs,
                proven=(
                    f"{topCandidate['account'].replace('_', ' ').title()} ratio {topCandidate['actual']:+.4f} against a Cagayan median of "
                    f"{topCandidate['expected']:+.4f} (z {topCandidate['signed_z']:+.1f}, p {finding['p']:.3f}). A lead, not proof of error."
                ),
                reason="",
                open="Check workbook schedules and Executive Summary notes for operational context.",
                sources=sources,
            )
        )

    return records + brokenTotalCards.cards()


def build_interactive_index(records):
    htmlTemplate = asset("index.html")
    htmlTemplate = htmlTemplate.replace(
        "Cagayan<span>/</span>2014 to 2025 Reports",
        "Cagayan and Region I<span>/</span>Sampaguita 2.5P",
    )
    htmlTemplate = htmlTemplate.replace(
        '<label><select id="year" aria-label="Fiscal year"><option value="">All Fiscal Years</option></select><svg><use href="#i-down"/></svg></label>',
        '<label><select id="region" aria-label="Region"><option value="">All Regions</option></select><svg><use href="#i-down"/></svg></label>\n    '
        '<label><select id="year" aria-label="Fiscal year"><option value="">All Fiscal Years</option></select><svg><use href="#i-down"/></svg></label>',
    )
    indexScript = asset("index.js")
    indexScript = indexScript.replace(
        '["year", "kind", "status"]', '["region", "year", "kind", "status"]'
    )
    indexScript = indexScript.replace(
        "[item.town, item.year, item.kind, item.title",
        "[item.region, item.town, item.year, item.kind, item.title",
    )
    payload = json.dumps(records, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    body = Template(htmlTemplate).substitute(
        findings=payload, script=indexScript, landscape=asset("landscape.svg")
    )
    page = screen("Discrepancy Review", body, "<!--controls-->", "index")
    return _finish(page, isStudy=False)


def build_runbook_page():
    freezeDigestFile = Path("artifacts/freezeManifest.sha256")
    freezeDigest = (
        freezeDigestFile.read_text(encoding="utf8").split()[0]
        if freezeDigestFile.exists()
        else "Not written"
    )
    body = asset("runbook.html").replace("{{freezeDigest}}", escapeHtml(freezeDigest))
    return _finish(report_page("Operations Runbook", body))


def build_all():
    OUT.mkdir(parents=True, exist_ok=True)
    regionOne = compute_region1_unsupervised()
    records = build_unified_findings(regionOne)

    pages = {
        "index.html": build_interactive_index(records),
        "Architecture.html": build_architecture_page(),
        "Region1-Unsupervised.html": build_region1_unsupervised_page(regionOne),
        "Runbook.html": build_runbook_page(),
    }
    for (href, label, _), make in zip(
        studyPages.PAGES,
        (
            studyPages.extraction,
            studyPages.proofs,
            studyPages.anomalies,
            studyPages.explanations,
            studyPages.gates_page,
        ),
        strict=True,
    ):
        body = _align_numeric_cells(make())
        pages[href] = _finish(report_page(label, body), isStudy=True)

    profileSources = [
        (href, label, group, pages[href])
        for group, links in MENU_GROUPS
        for href, label, _ in links
        if href in pages and href != "index.html"
    ]
    if questionPage.QUESTIONS.exists():
        questions = _load(questionPage.QUESTIONS)
        page = _finish(report_page("Teach Sampaguita", questionPage.render(questions)))
        pages["Teach.html"] = questionPage.with_questions(page, questions)
    pages["Profile.html"] = _finish(
        report_page("Municipality Profile", municipalityProfile.render(profileSources, records))
    )
    for href, page in pages.items():
        _write_page(href, page)

    return dict(
        index=str(OUT / "index.html"),
        total_findings=len(records),
        pages_written=[
            "index.html",
            "Architecture.html",
            "Region1-Unsupervised.html",
            "Extraction.html",
            "Proofs.html",
            "Explanations.html",
            "Anomalies.html",
            "Gates.html",
            "Runbook.html",
            "Profile.html",
            "Teach.html",
        ],
    )
