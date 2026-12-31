"""Orient physical columns only with explicit, reproducible evidence."""

from collections import Counter, defaultdict
from decimal import Decimal

from sampaguita.core.shared import ARCHIVE, read, save

CENT = Decimal(".01")
SIDES = ("left", "right")


def value(text):
    return Decimal(text) if text != "" else None


def unique(matches):
    return matches[0] if len(matches) == 1 else ""


def evidence(row, current, prior):
    left, right, printedChange = map(value, (row["left"], row["right"], row["change"]))
    if left is None or right is None:
        return "", ""
    calculatedSide = unique(
        [
            side
            for side, difference in zip(SIDES, (left - right, right - left))
            if printedChange is not None and printedChange != 0 and abs(difference - printedChange) <= CENT
        ]
    )
    workbookSide = unique(
        [
            side
            for side, ownValue, otherValue in (("left", left, right), ("right", right, left))
            if current is not None
            and prior is not None
            and abs(ownValue - current) <= CENT
            and abs(otherValue - prior) <= CENT
        ]
    )
    return calculatedSide, workbookSide


def decide(header, calculatedSide, workbookSide, confirmed):
    if header not in SIDES:
        return (
            (workbookSide, "invalid header reconstructed") if confirmed else ("", "hold invalid header")
        )
    if workbookSide and workbookSide != header:
        return (
            (workbookSide, "header and values reversed")
            if confirmed
            else ("", "hold conflicting sources")
        )
    if calculatedSide and calculatedSide != header:
        return (
            (header, "printed sign conflict") if workbookSide == header else ("", "hold sign conflict")
        )
    if calculatedSide == header or workbookSide == header:
        return header, "as printed"
    return "", "hold insufficient support"


def reconcile(group):
    votes = Counter(
        (row["header_page"], row["printed"], row["math_side"])
        for row in group
        if row["math_side"] and row["math_side"] == row["book_side"]
    )
    for row in group:
        calculatedSide, workbookSide = row["math_side"], row["book_side"]
        count = votes[row["header_page"], row["printed"], calculatedSide]
        confirmed = bool(
            calculatedSide and calculatedSide == workbookSide and count >= 2 and row["header_page"]
        )
        side, status = decide(row["printed"], calculatedSide, workbookSide, confirmed)
        if row["extraction"] != "pair":
            side, status = "", "hold " + row["extraction"]
        if row.get("unit", "").startswith("scale unresolved"):
            side, status = "", "hold " + row["unit"]
        row.update(
            current_side=side,
            decision=status,
            workbook_used_for_order=bool(side and (side != row["printed"] or calculatedSide != side)),
            supporting_rows=count,
            current=row[side] if side else "",
            prior=row["right" if side == "left" else "left"] if side else "",
        )
        current, prior, printedChange = map(value, (row["current"], row["prior"], row["change"]))
        residual = current - prior - printedChange if side and printedChange is not None else None
        row["change_residual"] = residual if residual is not None else ""
        row["arithmetic"] = (
            "unavailable"
            if residual is None
            else "exact"
            if not residual
            else "centavo"
            if abs(residual) <= CENT
            else "change mismatch"
        )
        differences = []
        for period in ("current", "prior"):
            pdfValue, bookValue = value(row[period]), value(row["book_" + period])
            difference = (
                pdfValue - bookValue if pdfValue is not None and bookValue is not None else ""
            )
            if difference != "":
                differences.append(abs(difference))
            row[period + "_pdf_minus_book"] = difference
        row["comparison"] = (
            "unresolved order"
            if not side
            else "document difference"
            if any(pdfValue > CENT for pdfValue in differences)
            else "incomplete comparison"
            if len(differences) < 2
            else "centavo"
            if any(differences)
            else "exact"
        )
        yield row


def run():
    records = read(ARCHIVE / "book.csv")
    books = {(record["town"], record["year"], record["line"], record["period"]): record for record in records}
    assert len(books) == len(records)
    groups = defaultdict(list)
    for row in read(ARCHIVE / "pairs.csv"):
        key = row["town"], row["year"], row["line"]
        for period, name in (("C", "current"), ("B", "prior")):
            cell = books.get((*key, period), {})
            row["book_" + name] = cell.get("value", "")
            row[name + "_status"] = cell.get("status", "no statement workbook")
            row[name + "_cell"] = cell.get("cell", "")
            row[name + "_axis"] = cell.get("axis", "")
            row["sheet"] = cell.get("sheet", "")
            row["workbook"] = cell.get("file", "")
            row["workbook_sha256"] = cell.get("sha256", "")
            row["workbook_headers"] = cell.get("headers", "")
        row["math_side"], row["book_side"] = evidence(
            row, value(row["book_current"]), value(row["book_prior"])
        )
        groups[key[:2]].append(row)
    rows = [row for group in groups.values() for row in reconcile(group)]
    save("evidence", rows)
    save(
        "review",
        [
            row
            for row in rows
            if row["decision"] != "as printed"
            or row["spacing_repaired"] == "True"
            or row["selection"] == "exact arithmetic breaks tie"
            or row["arithmetic"] != "exact"
            or row["comparison"] in ("document difference", "centavo")
        ],
    )
    print(Counter(row["decision"] for row in rows))
    print(Counter(row["comparison"] for row in rows))
    print(Counter(row["arithmetic"] for row in rows))
