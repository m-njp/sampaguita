import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import pairwise

from openpyxl.utils import column_index_from_string, get_column_letter

from sampaguita.core.shared import CACHE, CENT, DATA, RESULTS, read, sha, tabs, write_csv
from sampaguita.pdfReview.narrativeSearch import clean
from verification.checks.sourceCache import verify_cache

ROOT = RESULTS / "transferReview"
GENERAL = r"(?:gen(?:eral)?\.? fund|gf)"
TRUST = r"(?:trust fund|tf)"
EDUCATION = r"(?:special education fund|sef)"
FUND_LABEL = rf"{GENERAL}|general fund \(gf\)|{TRUST}|{EDUCATION}|consolidated|total"
TITLE = r"statement of (?:financial (?:performance|position)|cash flows?)"
ROLES = (("performance", "sender"), ("financial position", "balance"), ("cash flows?", "cash"))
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


def cell_text(cell):
    return " ".join(str(cell.get("value") or "").lower().split())


def row_label(row):
    return " ".join(cell_text(cell) for cell in row["cells"] if cell["type"] in ("s", "inlineStr"))


def column_index(cell):
    return column_index_from_string(re.match("[A-Z]+", cell["address"])[0])


def fund_column(rows, year, role, heading):
    years, funds = {}, []
    for cell in [cell for row in rows[:13] for cell in row["cells"]]:
        label = cell_text(cell)
        if re.fullmatch(r"(?:cy\s*)?20\d\d", label):
            years[column_index(cell)] = int(label[-4:])
        elif re.fullmatch(FUND_LABEL, label):
            funds.append((column_index(cell), label))
    target = dict(education=EDUCATION, sender=GENERAL).get(role, TRUST)
    if role != "education" and len(funds) > 1:
        found = [
            column
            for column, label in funds
            if re.search(target, label) and years.get(max((place for place in years if place <= column), default=0)) == year
        ]
        return found[0] if len(found) == 1 else None
    others = dict(education="general fund|trust fund", sender=r"special education|\b(?:sef|trust fund|tf)\b").get(
        role, r"special education|\b(?:sef|general fund|gf)\b"
    )
    isOwn = re.search(rf"\b{target}\b", heading) and not re.search(f"consolidat|{others}", heading)
    current = [column for column, value in years.items() if value == year]
    return current[0] if isOwn and len(current) == 1 else None


def entry_role(role, row, rows):
    label = row["label"]
    if role == "sender":
        if re.search(r"transfer.*to other funds", label):
            return "other out"
        if re.search(r"transfer.*from other funds", label):
            return "education in"
        if re.search(r"drrm|disaster risk", label) and re.search(r"transfer|unspent", label):
            return "sender" if re.search(r"unspent.*to (?:the )?(?:trust|tf)", label) else "related"
    elif role == "balance" and re.search(r"trust liabilit.{0,12}(?:disaster|l?drrm)", label):
        return "balance"
    elif role == "cash" and re.search("transfers? and subsid", label):
        above = "".join(item["label"] for item in rows if int(item["row"]) < int(row["row"])).replace(" ", "")
        return "cash" if above.rfind("inflow") > above.rfind("outflow") else None
    return None


def cell_reading(column, cell, isHidden):
    amount = Decimal(str(cell["value"])).quantize(CENT) if column and cell.get("type") == "n" and cell.get("value") not in (None, "") else ""
    if isHidden:
        return "hidden", amount
    if not column:
        return "held scope or year", amount
    if cell.get("value") in (None, ""):
        return "blank", amount
    return ("non-numeric" if amount == "" else "nonzero" if amount else "zero"), amount


def statement_entries(sheet, rows):
    heading = " ".join(row["label"] for row in rows[:9])
    role = next((role for words, role in ROLES if re.search(words, heading)), None)
    year = int(sheet["report_year"])
    entries = [(row, entry) for row in rows if (entry := entry_role(role, row, rows))]
    for row, entry in entries:
        column = fund_column(rows, year, "education" if entry == "education in" else role, heading)
        cell = next((cell for cell in row["cells"] if column_index(cell) == column), {})
        state, amount = cell_reading(column, cell, sheet["state"] != "visible" or row["hidden"] == "1")
        yield dict(
            town=sheet["town"],
            year=year,
            role=entry,
            state=state,
            amount=amount,
            file=sheet["file"],
            sheet=sheet["sheet"],
            cell=get_column_letter(column) + row["row"] if column else "",
            row=row["row"],
            label=row["label"],
            formula=cell.get("formula", ""),
        )


def context_rows(sheet, rows):
    for row in rows if sheet["state"] == "visible" else []:
        label = row["label"]
        isTransfer = "transfer" in label and "fund" in label
        isReciprocal = "due from other funds" in label and "due to other funds" in label
        if row["hidden"] != "1" and (isTransfer or isReciprocal):
            yield dict(
                town=sheet["town"],
                year=sheet["report_year"],
                file=sheet["file"],
                sheet=sheet["sheet"],
                row=row["row"],
                label=label[:250],
                values=" | ".join(f"{cell['address']}={cell.get('value')}" for cell in row["cells"] if cell["type"] == "n"),
                formulas=" | ".join(f"{cell['address']}={cell['formula']}" for cell in row["cells"] if cell.get("formula")),
            )


def check_source(item, hashes):
    if hashes[item["file"]] != item["sha256"]:
        raise ValueError(f"Cached source does not match the manifest for {item['file']}")


def read_statements(hashes):
    seen, context, groups = set(), [], defaultdict(list)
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


def audit(pages):
    texts = [clean(page["text"]) for page in pages]
    for index, page in enumerate(pages):
        passage, boundary = " ".join(texts[index : index + 2]), len(texts[index])
        hits = [(kind, hit) for kind, rule in RULES.items() for hit in re.finditer(rule, passage, re.IGNORECASE) if hit.start() < boundary]
        for kind, hit in hits:
            amount = unit = ""
            if hit.groups():
                printed, scale = Decimal(hit[1].replace(",", "")), 1_000_000 if hit[2] else 1
                amount, unit = printed * scale, Decimal(1).scaleb(printed.as_tuple().exponent) * scale
            yield dict(
                town=page["town"],
                year=page["year"],
                file=page["file"],
                page=page["page"],
                end_page=(pages[index + 1] if hit.end() > boundary else page)["page"],
                kind=kind,
                amount=amount,
                unit=unit,
                quote=passage[max(0, hit.start() - 65) : hit.end() + 95],
            )


def figure(rows, role):
    visible = [row for row in rows if row["role"] == role and row["state"] != "hidden"]
    values = {row["amount"] for row in visible if row["state"] in ("nonzero", "zero")}
    if len(values) > 1:
        return "conflict", None
    if values:
        amount = values.pop()
        return ("nonzero" if amount else "zero"), amount
    return " / ".join(sorted({row["state"] for row in visible})) or "no visible candidate", None


def verdict(amount, hits):
    kinds = {hit["kind"] for hit in hits}
    if "both omitted" in kinds:
        return "both omitted - review"
    if not amount or amount < 0:
        return "insufficient sender evidence"
    if "omission" not in kinds:
        isTable = any(hit["kind"] == "table" and hit["amount"] == amount for hit in hits)
        return "table lead" if isTable else "receipt unresolved"
    omission, *more = (hit for hit in hits if hit["kind"] == "omission")
    if more or "recorded balance" in kinds:
        return "manual review"
    if omission["unit"] <= CENT:
        return "exact omission" if amount == omission["amount"] else "different amount - review"
    return "rounded omission lead" if abs(amount - omission["amount"]) < omission["unit"] / 2 else "different amount - review"


def ledger_row(town, year, groups, available, hits):
    figures = {role: figure(groups[town, year], role) for role in ("sender", "balance", "cash", "other out", "education in")}
    sender, closing, incoming = (figures[role][1] for role in ("sender", "balance", "education in"))
    prior = figure(groups[town, year - 1], "balance")[1]
    change = closing - prior if closing is not None and prior is not None else None
    isPaired = incoming is not None and incoming > 0 and figures["other out"][1] == -incoming
    return dict(
        town=town,
        year=year,
        other_out_state=figures["other out"][0],
        other_out=figures["other out"][1],
        education_in_state=figures["education in"][0],
        education_in=incoming,
        pair="equal opposite totals" if isPaired else "unresolved",
        sender_state=figures["sender"][0] if (town, year) in available else "no readable workbook",
        sender=sender,
        trust_state=figures["balance"][0],
        closing=closing,
        prior_closing=prior,
        change=change,
        change_matches=bool(sender and change == sender),
        cash_state=figures["cash"][0],
        transfers_and_subsidies=figures["cash"][1],
        audit=" | ".join(dict.fromkeys(hit["kind"] for hit in hits)),
        finding=verdict(sender, hits),
    )


def print_summary(ledger):
    print(f"Reviewed {len(ledger):,} reports.")
    for field, title in (("sender_state", "Sending fund evidence"), ("finding", "Audit findings")):
        print(title)
        for label, count in Counter(row[field] for row in ledger).most_common():
            print(f"  {count:>4}  {label.capitalize()}")
    print("Reports to inspect")
    for row in ledger:
        notes = (
            (row["finding"] not in ("receipt unresolved", "insufficient sender evidence"), row["finding"]),
            (row["pair"] != "unresolved", f"equal opposite totals of PHP {row['education_in'] or 0:,.2f}"),
            (row["change_matches"], "closing balance change matches the transfer"),
            ("recorded balance" in row["audit"], "audit mentions a recorded balance"),
        )
        if details := [words for isTrue, words in notes if isTrue]:
            details += [f"sender PHP {row['sender']:,.2f}"] if row["sender"] is not None else []
            print(f"  {row['town']} {row['year']}  {' | '.join(details)}")
    print(f"Review table saved to {(ROOT / 'review.csv').resolve()}")


def run():
    ROOT.mkdir(parents=True, exist_ok=True)
    if not all((CACHE / name).exists() for name in ("pages.jsonl", "sheets.jsonl")):
        raise FileNotFoundError("Build the full archive first")
    books, documents = read(DATA / "financial-statements/index.csv"), read(DATA / "finances/documents.csv")
    hashes = {item["file"]: item["sha256"] for item in books + documents}
    verify_cache()
    for path, digest in hashes.items():
        if sha(DATA / path) != digest:
            raise ValueError(f"Source checksum mismatch for {path}")
    groups, seen = read_statements(hashes)
    available = {(book["municipality"], int(book["report_year"])) for book in books if book["file"] in seen}
    pages = defaultdict(list)
    with (CACHE / "pages.jsonl").open(encoding="utf8") as stream:
        for page in map(json.loads, stream):
            check_source(page, hashes)
            pages[page["file"]].append(page)
    print(f"Read {len(pages):,} PDFs with {sum(map(len, pages.values())):,} pages.")
    ledger, passages = [], []
    for document in documents:
        if not pages[document["file"]]:
            raise ValueError(f"No pages found for {document['file']}")
        hits = list(audit(pages[document["file"]]))
        passages += hits
        ledger.append(ledger_row(document["town"], int(document["fiscal_year"]), groups, available, hits))
    write_csv(ROOT / "review.csv", ledger)
    write_csv(ROOT / "cells.csv", [row for group in groups.values() for row in group])
    write_csv(ROOT / "passages.csv", passages)
    print_summary(ledger)
