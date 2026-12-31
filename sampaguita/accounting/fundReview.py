"""Compare fund statements with audit passages. A balance alone cannot prove receipt."""

import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import pairwise

from openpyxl.utils import column_index_from_string, get_column_letter

from sampaguita.core.shared import CACHE, DATA, RESULTS, read, sha, tabs, write_csv
from verification.checks.sourceCache import verify_cache

ROOT = RESULTS / "transferReview"
CENT = Decimal("0.01")
GENERAL = r"(?:gen(?:eral)?\.? fund|gf)"
TRUST = r"(?:trust fund|tf)"
EDUCATION = r"(?:special education fund|sef)"
FUND_LABEL = rf"{GENERAL}|general fund \(gf\)|{TRUST}|{EDUCATION}|consolidated|total"
TITLE = r"statement of (?:financial (?:performance|position)|cash flows?)"


def cell_text(cell):
    return " ".join(str(cell.get("value") or "").lower().split())


def row_label(row):
    return " ".join(cell_text(cell) for cell in row["cells"] if cell["type"] in ("s", "inlineStr"))


def column_index(cell):
    return column_index_from_string(re.match("[A-Z]+", cell["address"])[0])


def fund_column(rows, year, role, heading):
    years = {}
    funds = []
    for row in rows[:13]:
        for cell in row["cells"]:
            label = cell_text(cell)
            if re.fullmatch(r"(?:cy\s*)?20\d\d", label):
                years[column_index(cell)] = int(label[-4:])
            elif re.fullmatch(FUND_LABEL, label):
                funds.append((column_index(cell), label))

    current = [column for column, value in years.items() if value == year]
    if role == "education":
        if re.search(r"\b" + EDUCATION + r"\b", heading) and not re.search(
            "general fund|trust fund|consolidat", heading
        ):
            return current[0] if len(current) == 1 else None
        return None

    target = GENERAL if role == "sender" else TRUST
    if len(funds) > 1:
        matches = []
        for column, label in funds:
            yearColumn = max((position for position in years if position <= column), default=0)
            if re.search(target, label) and years.get(yearColumn) == year:
                matches.append(column)
        return matches[0] if len(matches) == 1 else None

    otherFund = r"trust fund|tf" if role == "sender" else r"general fund|gf"
    if (
        len(current) == 1
        and re.search(r"\b" + target + r"\b", heading)
        and not re.search(rf"\b(?:sef|{otherFund})\b", heading)
        and not re.search(r"consolidat|special education", heading)
    ):
        return current[0]
    return None


def entry_role(role, row, rows):
    label = row["label"]
    if role == "sender":
        if re.search(r"transfer.*to other funds", label):
            return "other out"
        if re.search(r"transfer.*from other funds", label):
            return "education in"
        if re.search(r"drrm|disaster risk", label) and re.search(r"transfer|unspent", label):
            return "sender" if re.search(r"unspent.*to (?:the )?(?:trust|tf)", label) else "related"
    elif role == "balance":
        if re.search(r"trust liabilit.{0,12}(?:disaster|l?drrm)", label):
            return "balance"
    elif role == "cash" and re.search("transfers? and subsid", label):
        preceding = "".join(item["label"] for item in rows if int(item["row"]) < int(row["row"]))
        sections = preceding.replace(" ", "")
        if sections.rfind("inflow") > sections.rfind("outflow"):
            return "cash"
    return None


def statement_entries(sheet, rows):
    heading = " ".join(row["label"] for row in rows[:9])
    if "performance" in heading:
        role = "sender"
    elif "financial position" in heading:
        role = "balance"
    elif re.search("cash flows?", heading):
        role = "cash"
    else:
        return

    year = int(sheet["report_year"])
    primaryColumn = fund_column(rows, year, role, heading)
    for row in rows:
        entry = entry_role(role, row, rows)
        if not entry:
            continue
        column = primaryColumn
        if entry == "education in":
            column = fund_column(rows, year, "education", heading)
        cell = next((cell for cell in row["cells"] if column_index(cell) == column), {})
        amount = ""
        if not column:
            state = "held scope or year"
        elif cell.get("value") in (None, ""):
            state = "blank"
        elif cell.get("type") == "n":
            amount = Decimal(str(cell["value"])).quantize(CENT)
            state = "nonzero" if amount else "zero"
        else:
            state = "non-numeric"
        if sheet["state"] != "visible" or row["hidden"] == "1":
            state = "hidden"
        yield {
            "town": sheet["town"],
            "year": year,
            "role": entry,
            "state": state,
            "amount": amount,
            "file": sheet["file"],
            "sheet": sheet["sheet"],
            "cell": get_column_letter(column) + row["row"] if column else "",
            "row": row["row"],
            "label": row["label"],
            "formula": cell.get("formula", ""),
        }


def context_rows(sheet, rows):
    if sheet["state"] != "visible":
        return
    for row in rows:
        label = row["label"]
        transfer = "transfer" in label and "fund" in label
        reciprocal = "due from other funds" in label and "due to other funds" in label
        if row["hidden"] == "1" or not (transfer or reciprocal):
            continue
        yield {
            "town": sheet["town"],
            "year": sheet["report_year"],
            "file": sheet["file"],
            "sheet": sheet["sheet"],
            "row": row["row"],
            "label": label[:250],
            "values": " | ".join(
                f"{cell['address']}={cell.get('value')}" for cell in row["cells"] if cell["type"] == "n"
            ),
            "formulas": " | ".join(
                f"{cell['address']}={cell['formula']}" for cell in row["cells"] if cell.get("formula")
            ),
        }


def check_source(item, hashes):
    if hashes[item["file"]] != item["sha256"]:
        raise ValueError(f"Cached source does not match the manifest for {item['file']}")


def read_statements(hashes):
    seen = set()
    context = []
    groups = defaultdict(list)
    for sheet in tabs():
        check_source(sheet, hashes)
        seen.add(sheet["file"])
        rows = [{**row, "label": row_label(row)} for row in sheet["rows"]]
        context.extend(context_rows(sheet, rows))
        titles = [index for index, row in enumerate(rows) if re.search(TITLE, row["label"])]
        for start, end in pairwise([0, *titles[1:], len(rows)]):
            for entry in statement_entries(sheet, rows[start:end]):
                groups[entry["town"], entry["year"]].append(entry)
    write_csv(ROOT / "context.csv", context)
    print(f"Read {len(seen):,} workbooks.")
    return groups, seen


MONEY = r"(?:₱|P|P=)?\s*([\d,]+\.\d+)( million)?"
RULES = {
    "omission": r"(?:unspent|unexpended)[^.]{0,220}?(?:qrf|quick response|drrm|disaster risk|mitigation)[^.]{0,150}?"
    + MONEY
    + r",?\s+(?:was|were) not recognized (?:in the trust fund books|under the trust liabilit\w+.{0,6}DRRMF)",
    "recorded balance": r"unexpended (?:local disaster risk reduction management fund \(ldrrmf\)|ldrrm fund) totaling (?:to )?"
    + MONEY
    + r", recorded in the trust (?:[ivx]+ )?liabilit\w+.{0,6}DRRMF",
    "table": r"trust liabilit\w+\s*[-–]\s*L?DRRMF?\s+" + MONEY,
    "both omitted": r"trust liabilit\w+.{0,45}trust fund books and transfer.{0,100}general fund books were not recognized",
    "other review": r"(?:not (?:recorded|recognized|taken up|transferred)|non.recording|unrecorded).{0,90}transfer|transfer.{0,150}(?:not recorded|not recognized|unrecorded|not taken up|not transferred)|not recorded in the trust liabilit\w+.{0,6}DRRMF",
}


def audit(pages):
    texts = [" ".join(page["text"].replace("\x02", "-").replace("\xad", "-").split()) for page in pages]
    for index, page in enumerate(pages):
        passage = " ".join(texts[index : index + 2])
        boundary = len(texts[index])
        for kind, rule in RULES.items():
            for match in re.finditer(rule, passage, re.IGNORECASE):
                if match.start() >= boundary:
                    continue
                amount = unit = ""
                if match.groups():
                    printed = Decimal(match[1].replace(",", ""))
                    scale = 1_000_000 if match[2] else 1
                    amount = printed * scale
                    unit = Decimal(1).scaleb(printed.as_tuple().exponent) * scale
                endPage = pages[index + 1] if match.end() > boundary else page
                yield {
                    "town": page["town"],
                    "year": page["year"],
                    "file": page["file"],
                    "page": page["page"],
                    "end_page": endPage["page"],
                    "kind": kind,
                    "amount": amount,
                    "unit": unit,
                    "quote": passage[max(0, match.start() - 65) : match.end() + 95],
                }


def figure(rows, role):
    visible = [row for row in rows if row["role"] == role and row["state"] != "hidden"]
    values = {row["amount"] for row in visible if row["state"] in ("nonzero", "zero")}
    if len(values) > 1:
        return "conflict", None
    if values:
        amount = values.pop()
        return ("nonzero" if amount else "zero"), amount
    states = sorted({row["state"] for row in visible})
    return " / ".join(states) or "no visible candidate", None


def verdict(amount, hits):
    kinds = {hit["kind"] for hit in hits}
    if "both omitted" in kinds:
        return "both omitted - review"
    if not amount or amount < 0:
        return "insufficient sender evidence"
    if "omission" in kinds:
        omissions = [hit for hit in hits if hit["kind"] == "omission"]
        if len(omissions) != 1 or "recorded balance" in kinds:
            return "manual review"
        omission = omissions[0]
        unit = omission["unit"]
        if unit <= CENT and amount == omission["amount"]:
            return "exact omission"
        if unit > CENT and abs(amount - omission["amount"]) < unit / 2:
            return "rounded omission lead"
        return "different amount - review"
    if any(hit["kind"] == "table" and hit["amount"] == amount for hit in hits):
        return "table lead"
    return "receipt unresolved"


def ledger_row(town, year, groups, available, hits):
    rows = groups[town, year]
    senderState, sender = figure(rows, "sender")
    if (town, year) not in available:
        senderState = "no readable workbook"
    trustState, closing = figure(rows, "balance")
    _, prior = figure(groups[town, year - 1], "balance")
    change = closing - prior if closing is not None and prior is not None else None
    cashState, cash = figure(rows, "cash")
    outgoingState, outgoing = figure(rows, "other out")
    incomingState, incoming = figure(rows, "education in")
    paired = incoming is not None and incoming > 0 and outgoing == -incoming
    return {
        "town": town,
        "year": year,
        "other_out_state": outgoingState,
        "other_out": outgoing,
        "education_in_state": incomingState,
        "education_in": incoming,
        "pair": "equal opposite totals" if paired else "unresolved",
        "sender_state": senderState,
        "sender": sender,
        "trust_state": trustState,
        "closing": closing,
        "prior_closing": prior,
        "change": change,
        "change_matches": bool(sender and change == sender),
        "cash_state": cashState,
        "transfers_and_subsidies": cash,
        "audit": " | ".join(dict.fromkeys(hit["kind"] for hit in hits)),
        "finding": verdict(sender, hits),
    }


def print_summary(ledger):
    print(f"Reviewed {len(ledger):,} reports.")
    for field, title in (("sender_state", "Sending fund evidence"), ("finding", "Audit findings")):
        print(title)
        for label, count in Counter(row[field] for row in ledger).most_common():
            print(f"  {count:>4}  {label.capitalize()}")
    print("Reports to inspect")
    for row in ledger:
        details = []
        if row["finding"] not in ("receipt unresolved", "insufficient sender evidence"):
            details.append(row["finding"])
        if row["pair"] != "unresolved":
            details.append(f"equal opposite totals of PHP {row['education_in']:,.2f}")
        if row["change_matches"]:
            details.append("closing balance change matches the transfer")
        if "recorded balance" in row["audit"]:
            details.append("audit mentions a recorded balance")
        if details:
            if row["sender"] is not None:
                details.append(f"sender PHP {row['sender']:,.2f}")
            print(f"  {row['town']} {row['year']}  {' | '.join(details)}")
    print(f"Review table saved to {(ROOT / 'review.csv').resolve()}")


def run():
    ROOT.mkdir(parents=True, exist_ok=True)
    if not all((CACHE / name).exists() for name in ("pages.jsonl", "sheets.jsonl")):
        raise FileNotFoundError("Build the full archive first")
    books = read(DATA / "financial-statements/index.csv")
    documents = read(DATA / "finances/documents.csv")
    hashes = {item["file"]: item["sha256"] for item in books + documents}
    verify_cache()
    for path, digest in hashes.items():
        if sha(DATA / path) != digest:
            raise ValueError(f"Source checksum mismatch for {path}")

    groups, seen = read_statements(hashes)
    available = {
        (book["municipality"], int(book["report_year"])) for book in books if book["file"] in seen
    }
    pages = defaultdict(list)
    with (CACHE / "pages.jsonl").open(encoding="utf8") as stream:
        for line in stream:
            page = json.loads(line)
            check_source(page, hashes)
            pages[page["file"]].append(page)
    print(f"Read {len(pages):,} PDFs with {sum(map(len, pages.values())):,} pages.")

    ledger = []
    passages = []
    for document in documents:
        report = pages[document["file"]]
        if not report:
            raise ValueError(f"No pages found for {document['file']}")
        hits = list(audit(report))
        passages.extend(hits)
        ledger.append(
            ledger_row(document["town"], int(document["fiscal_year"]), groups, available, hits)
        )
    write_csv(ROOT / "review.csv", ledger)
    write_csv(ROOT / "cells.csv", [row for group in groups.values() for row in group])
    write_csv(ROOT / "passages.csv", passages)
    print_summary(ledger)
