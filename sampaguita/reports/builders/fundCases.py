"""Curated workbook follow-ups, kept separate from the PDF-only findings."""

from contextlib import closing
from decimal import Decimal

from openpyxl import load_workbook

from sampaguita.core.shared import ARCHIVE, DATA, RESULTS, TRACES, money, read, sha
from sampaguita.pdfReview.revisionTraces import require

FUNDS = RESULTS / "transferReview"
FORM_8 = (
    "https://solanacagayan.gov.ph/wp-content/uploads/2023/10/"
    "LOCAL-DISASTER-RISK-REDUCTION-AND-MANAGEMENT-FUND-UTILIZATION.pdf#page=1"
)


def source_book(manifest, record, file):
    source = manifest[file]
    require(
        source["municipality"] == record["town"]
        and source["report_year"] == record["year"]
        and sha(DATA / file) == source["sha256"],
        f"Check the source workbook for {record['town']} {record['year']}",
    )
    return closing(load_workbook(DATA / file, read_only=True, data_only=True))


def net_case(row, statement, manifest):
    fiscalYear = int(row["year"]) - (row["side"] == "prior")
    file, sheet = statement["workbook"], statement["sheet"]
    require(
        statement["pdf"] == row["file"] and int(statement["fiscal_year"]) == fiscalYear, "Wrong period"
    )
    column = statement["axis"].rstrip("0123456789")
    with source_book(manifest, row, file) as book:
        table = book[sheet]
        require(table[statement["axis"]].value == fiscalYear, "Year heading changed")
        end = table[statement["closing_cell"]].row
        income, expense, operating, first, second, printed = [
            money(table[address].value)
            for address in (
                statement["revenue_cell"],
                statement["expenses_cell"],
                f"{column}{end - 4}",
                f"{column}{end - 2}",
                f"{column}{end - 1}",
                statement["closing_cell"],
            )
        ]
    require(
        (income, expense, operating, printed)
        == tuple(Decimal(row[key]) for key in ("income", "expense", "computed", "printed"))
        and income - expense == operating
        and operating + first + second == printed
        and operating - printed == Decimal(row["residual"]),
        f"Net income no longer reconciles in {file}",
    )
    if sheet == "SFPerformance":
        labels = ["Incoming Transfers", "Outgoing Transfers"]
        explanation = "The workbook adds incoming transfers and assistance, then deducts outgoing amounts. The result matches the printed net income."
    elif sheet == "Financial Performance":
        labels = ["Assistance and Subsidy", "Outgoing Transfers"]
        explanation = "The workbook deducts outgoing transfers and any assistance from the operating result. This gives the printed net income."
    else:
        raise ValueError(f"Review the net income layout in {file}")
    return {
        "town": row["town"],
        "year": fiscalYear,
        "kind": "Net Income",
        "title": "Net Income Gap",
        "status": "Explained",
        "amount": str(abs(operating - printed)),
        "figures": [
            ["Operating Result", str(operating)],
            [labels[0], str(first)],
            [labels[1], str(second)],
            ["Printed Net Income", str(printed)],
        ],
        "proven": explanation,
        "reason": "",
        "open": "The figures reconcile. They cannot establish how the summary was prepared.",
        "sources": [
            [f"{row['year']} Summary p. {row['page']}", row["file"], row["page"]],
            [
                f"{sheet} {statement['revenue_cell']}, {statement['expenses_cell']}, {column}{end - 4}, {column}{end - 2}:{column}{end}",
                file,
                "",
            ],
        ],
    }


def transfer_case(record, cells, passages, manifest):
    town, year = record["town"], record["year"]
    finding = record["finding"]
    kind = {"both omitted - review": "both omitted", "table lead": "table"}.get(finding, "omission")
    [note] = [row for row in passages if row["kind"] == kind]
    page = note["page"]
    sources = [[f"{year} Summary p. {page}", note["file"], page]]
    amount = None
    reason = ""
    flow = None
    if kind == "both omitted":
        title, status = "Unrecorded Transfer", "Unresolved"
        figures = []
        flow = ["Omitted", "Omitted"]
        require((town, year, page) == ("Gattaran", "2020", "5"), "Review the unverified balance")
        sources.insert(0, [f"{year} Summary p. 4", note["file"], "4"])
        proven = "COA says both funds omitted the year-end transfer of unspent disaster funds."
        remaining = "COA could not verify the disclosed ₱2,051,624.86 balance. The actual amount due for transfer remains unknown."
    else:
        [sender] = [cell for cell in cells if cell["role"] == "sender" and cell["state"] == "nonzero"]
        with source_book(manifest, record, sender["file"]) as book:
            amount = money(book[sender["sheet"]][sender["cell"]].value)
            require(
                amount == Decimal(record["sender"]) == Decimal(sender["amount"]) > 0,
                "Sender amount changed",
            )
            sources.append([f"{sender['sheet']} {sender['cell']}", sender["file"], ""])
            figures = [
                ["General Fund Transfer", str(amount)],
                ["COA Finding", str(money(note["amount"]))],
            ]
            if finding == "rounded omission lead":
                require(
                    abs(amount - Decimal(note["amount"])) < Decimal(note["unit"]) / 2,
                    "Rounded match changed",
                )
                figures[1][0] = "COA Amount (Rounded)"
                title, status = "Rounded Transfer Match", "Inferred"
                proven = "COA reported unspent disaster funds missing from the Trust liability account at year-end."
                reason = "The General Fund amount matches COA’s figure when rounded to the nearest thousand pesos."
                remaining = "The rounded figure cannot establish the exact amount to the centavo."
            elif finding == "exact omission":
                require(amount == Decimal(note["amount"]), "Omission amount changed")
                figures = []
                flow = ["Recorded", "Omitted"]
                title, status = "Trust Fund Omission", "Explained"
                proven = "The General Fund recorded the transfer. COA says the Trust Fund omitted it and understated its liability by the same amount."
                remaining = (
                    "The records do not establish when cash moved or when the entry was corrected."
                )
                sources.insert(1, [f"{year} Summary p. 5", note["file"], "5"])
            else:
                require(
                    (town, year) == ("Solana", "2022")
                    and amount == Decimal(note["amount"]) == Decimal("5877939.54"),
                    "Check the Form 8 reference",
                )
                [balance] = [
                    cell for cell in cells if cell["role"] == "balance" and cell["state"] == "nonzero"
                ]
                require(balance["file"] == sender["file"], "Different annexes")
                reported = money(book[balance["sheet"]][balance["cell"]].value)
                require(
                    reported == Decimal(balance["amount"]) == Decimal("109027.17"),
                    "Check the Form 8 balance",
                )
                sources.insert(0, [f"{year} Summary p. 3", note["file"], "3"])
                figures.extend(
                    [
                        ["Reported Trust Liability", str(reported)],
                        ["Reconstructed Liability", str(reported + amount)],
                    ]
                )
                sources.extend(
                    [
                        [f"{balance['sheet']} {balance['cell']}", balance["file"], ""],
                        ["2023 Q1 Form 8 p. 1", FORM_8, ""],
                    ]
                )
                title, status = "Trust Liability Shortfall", "Inferred"
                proven = "COA reported an understatement equal to the recorded transfer. Solana’s next disclosure lists the 2021 and 2022 balances separately."
                reason = "The year-end liability matches the 2021 balance alone. Adding the 2022 transfer accounts for the full shortfall."
                remaining = "The posting date and reason for the omission remain unknown."
    return {
        "town": town,
        "year": int(year),
        "kind": "Fund Transfer",
        "title": title,
        "status": status,
        "amount": str(amount) if amount is not None else None,
        "figures": figures,
        "flow": flow,
        "proven": proven,
        "reason": reason,
        "open": remaining,
        "sources": sources,
    }


def cases():
    manifest = {row["file"]: row for row in read(DATA / "financial-statements/index.csv")}
    statements = {(row["town"], row["year"], row["period"]): row for row in read(ARCHIVE / "reconciliation.csv")}
    for row in read(TRACES / "net_checks.csv"):
        if Decimal(row["residual"]):
            period = {"current": "C", "prior": "B"}[row["side"]]
            yield net_case(row, statements[row["town"], row["year"], period], manifest)

    cells = read(FUNDS / "cells.csv")
    passages = read(FUNDS / "passages.csv")
    for record in read(FUNDS / "review.csv"):
        if record["finding"] in {
            "exact omission",
            "rounded omission lead",
            "table lead",
            "both omitted - review",
        }:

            def matches(row, record=record):
                return (row["town"], row["year"]) == (record["town"], record["year"])

            yield transfer_case(
                record,
                [row for row in cells if matches(row)],
                [row for row in passages if matches(row)],
                manifest,
            )
