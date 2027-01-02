from contextlib import closing
from decimal import Decimal

from openpyxl import load_workbook

from sampaguita.core.shared import ARCHIVE, DATA, RESULTS, TRACES, money, read, sha

FUNDS = RESULTS / "transferReview"
FORM_8 = (
    "https://solanacagayan.gov.ph/wp-content/uploads/2023/10/"
    "LOCAL-DISASTER-RISK-REDUCTION-AND-MANAGEMENT-FUND-UTILIZATION.pdf#page=1"
)
NET_LAYOUTS = {
    "SFPerformance": (
        "Incoming Transfers",
        "The workbook adds incoming transfers and assistance, then deducts outgoing amounts. The result matches the printed net income.",
    ),
    "Financial Performance": (
        "Assistance and Subsidy",
        "The workbook deducts outgoing transfers and any assistance from the operating result. This gives the printed net income.",
    ),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def source_book(manifest, record, file):
    source = manifest[file]
    isSame = (source["municipality"], source["report_year"]) == (record["town"], record["year"]) and sha(DATA / file) == source["sha256"]
    require(isSame, f"Check the source workbook for {record['town']} {record['year']}")
    return closing(load_workbook(DATA / file, read_only=True, data_only=True))


def net_case(row, statement, manifest):
    fiscalYear = int(row["year"]) - (row["side"] == "prior")
    file, sheet = statement["workbook"], statement["sheet"]
    require(statement["pdf"] == row["file"] and int(statement["fiscal_year"]) == fiscalYear, "Wrong period")
    require(sheet in NET_LAYOUTS, f"Review the net income layout in {file}")
    column = statement["axis"].rstrip("0123456789")
    with source_book(manifest, row, file) as book:
        table = book[sheet]
        require(table[statement["axis"]].value == fiscalYear, "Year heading changed")
        end = table[statement["closing_cell"]].row
        places = [statement["revenue_cell"], statement["expenses_cell"], *(f"{column}{end - above}" for above in (4, 2, 1, 0))]
        income, expense, operating, first, second, printed = (money(table[place].value) for place in places)
    isSame = (income, expense, operating, printed) == tuple(Decimal(row[key]) for key in ("income", "expense", "computed", "printed"))
    addsUp = income - expense == operating and operating + first + second == printed and operating - printed == Decimal(row["residual"])
    require(isSame and addsUp, f"Net income no longer reconciles in {file}")
    label, explanation = NET_LAYOUTS[sheet]
    figures = [("Operating Result", operating), (label, first), ("Outgoing Transfers", second), ("Printed Net Income", printed)]
    return dict(
        town=row["town"],
        year=fiscalYear,
        kind="Net Income",
        title="Net Income Gap",
        status="Explained",
        amount=str(abs(operating - printed)),
        figures=[[name, str(amount)] for name, amount in figures],
        proven=explanation,
        reason="",
        open="The figures reconcile. They cannot establish how the summary was prepared.",
        sources=[
            [f"{row['year']} Summary p. {row['page']}", row["file"], row["page"]],
            [f"{sheet} {places[0]}, {places[1]}, {places[2]}, {places[3]}:{places[5]}", file, ""],
        ],
    )


def read_cell(book, cell):
    amount = money(book[cell["sheet"]][cell["cell"]].value)
    return amount, [f"{cell['sheet']} {cell['cell']}", cell["file"], ""]


def both_omitted(note, page):
    require((note["town"], note["year"], note["page"]) == ("Gattaran", "2020", "5"), "Review the unverified balance")
    return dict(
        title="Unrecorded Transfer",
        status="Unresolved",
        amount=None,
        figures=[],
        flow=["Omitted", "Omitted"],
        proven="COA says both funds omitted the year-end transfer of unspent disaster funds.",
        open="COA could not verify the disclosed ₱2,051,624.86 balance. The actual amount due for transfer remains unknown.",
        sources=[page("4"), page(note["page"])],
    )


def rounded_match(note, page, amount, sender):
    require(abs(amount - Decimal(note["amount"])) < Decimal(note["unit"]) / 2, "Rounded match changed")
    return dict(
        title="Rounded Transfer Match",
        status="Inferred",
        figures=[["General Fund Transfer", str(amount)], ["COA Amount (Rounded)", str(money(note["amount"]))]],
        proven="COA reported unspent disaster funds missing from the Trust liability account at year-end.",
        reason="The General Fund amount matches COA’s figure when rounded to the nearest thousand pesos.",
        open="The rounded figure cannot establish the exact amount to the centavo.",
        sources=[page(note["page"]), sender],
    )


def exact_omission(note, page, amount, sender):
    require(amount == Decimal(note["amount"]), "Omission amount changed")
    return dict(
        title="Trust Fund Omission",
        status="Explained",
        figures=[],
        flow=["Recorded", "Omitted"],
        proven="The General Fund recorded the transfer. COA says the Trust Fund omitted it and understated its liability by the same amount.",
        open="The records do not establish when cash moved or when the entry was corrected.",
        sources=[page(note["page"]), page("5"), sender],
    )


def trust_shortfall(note, page, amount, sender, cells, book):
    isKnown = (note["town"], note["year"]) == ("Solana", "2022") and amount == Decimal(note["amount"]) == Decimal("5877939.54")
    require(isKnown, "Check the Form 8 reference")
    [balance] = [cell for cell in cells if cell["role"] == "balance" and cell["state"] == "nonzero"]
    require(balance["file"] == sender[1], "Different annexes")
    reported, balanceSource = read_cell(book, balance)
    require(reported == Decimal(balance["amount"]) == Decimal("109027.17"), "Check the Form 8 balance")
    return dict(
        title="Trust Liability Shortfall",
        status="Inferred",
        figures=[
            ["General Fund Transfer", str(amount)],
            ["COA Finding", str(money(note["amount"]))],
            ["Reported Trust Liability", str(reported)],
            ["Reconstructed Liability", str(reported + amount)],
        ],
        proven="COA reported an understatement equal to the recorded transfer. Solana’s next disclosure lists the 2021 and 2022 balances separately.",
        reason="The year-end liability matches the 2021 balance alone. Adding the 2022 transfer accounts for the full shortfall.",
        open="The posting date and reason for the omission remain unknown.",
        sources=[page("3"), page(note["page"]), sender, balanceSource, ["2023 Q1 Form 8 p. 1", FORM_8, ""]],
    )


NOTES = {"both omitted - review": "both omitted", "table lead": "table", "exact omission": "omission", "rounded omission lead": "omission"}


def transfer_case(record, cells, passages, manifest):
    finding, year = record["finding"], record["year"]
    [note] = [row for row in passages if row["kind"] == NOTES[finding]]

    def page(number):
        return [f"{year} Summary p. {number}", note["file"], number]

    about = dict(town=record["town"], year=int(year), kind="Fund Transfer", reason="", flow=None)
    if finding == "both omitted - review":
        return about | both_omitted(note, page)
    [sender] = [cell for cell in cells if cell["role"] == "sender" and cell["state"] == "nonzero"]
    with source_book(manifest, record, sender["file"]) as book:
        amount, source = read_cell(book, sender)
        require(amount == Decimal(record["sender"]) == Decimal(sender["amount"]) > 0, "Sender amount changed")
        about["amount"] = str(amount)
        if finding == "table lead":
            return about | trust_shortfall(note, page, amount, source, cells, book)
        return about | (rounded_match if finding == "rounded omission lead" else exact_omission)(note, page, amount, source)


def cases():
    manifest = {row["file"]: row for row in read(DATA / "financial-statements/index.csv")}
    statements = {(row["town"], row["year"], row["period"]): row for row in read(ARCHIVE / "reconciliation.csv")}
    for row in read(TRACES / "net_checks.csv"):
        if Decimal(row["residual"]):
            period = {"current": "C", "prior": "B"}[row["side"]]
            yield net_case(row, statements[row["town"], row["year"], period], manifest)
    tables = [read(FUNDS / f"{name}.csv") for name in ("cells", "passages")]
    for record in read(FUNDS / "review.csv"):
        if record["finding"] in NOTES:
            place = record["town"], record["year"]
            yield transfer_case(record, *([row for row in table if (row["town"], row["year"]) == place] for table in tables), manifest)
