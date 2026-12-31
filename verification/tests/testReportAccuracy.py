"""Check saved findings against the original PDF text, arithmetic and rendered reports."""

import re
from collections import Counter, defaultdict
from decimal import Decimal

import pypdfium2 as pdfium

from sampaguita.core.shared import ARCHIVE, DATA, SUMMARIES, TRACES, read, sha
from verification.packages.verifyPublishedSummaries import verify_pdf


def amount_token(raw, formatted):
    value = Decimal(raw)
    whole, cents = f"{abs(value):,.2f}".split(".")
    if formatted:
        whole = whole.replace(",", r",?\s*")
        cents = r"\s*" + r"\s*".join(cents) + ("?" if cents.endswith("0") else "")
    amount = whole + r"\." + cents
    if value < 0:
        return rf"(?:\(\s*[P₱=]*\s*{amount}\s*\)|[-−–]\s*[P₱=]*\s*{amount})"
    return amount


def match_triplet(row, text):
    for formatted in (False, True):
        order = ("current", "prior") if row["printed"] == "left" else ("prior", "current")
        values = [amount_token(row[field], formatted) for field in (*order, "change")]
        matches = list(re.finditer(r"(?<![\d,.\-−(])" + r"[\sP₱=]+".join(values) + r"(?!\d)", text))
        if len(matches) != 1:
            continue
        context = text[max(0, matches[0].start() - 230) : matches[0].start()]
        if re.search(r"[\(−-]\s*[P₱=]*\s*$", context) and Decimal(row[order[0]]) >= 0:
            continue
        return "format" if formatted else "literal", context
    return "review", ""


def test_signed_amounts_on_cited_pdf_pages():
    byFile = defaultdict(list)
    for row in read(SUMMARIES / "summary_lines.csv"):
        byFile[row["file"]].append(row)
    results = Counter()
    assert len(byFile) == 348
    for file, rows in byFile.items():
        assert {row["sha256"] for row in rows} == {sha(DATA / file)}
        with pdfium.PdfDocument(DATA / file) as document:
            pages = {}
            for row in rows:
                if not row["computed"]:
                    results["unscored"] += 1
                    continue
                page = int(row["page"])
                if page not in pages:
                    sheet = document[page - 1]
                    stream = sheet.get_textpage()
                    pages[page] = stream.get_text_bounded()
                    stream.close()
                    sheet.close()
                outcome, context = match_triplet(row, pages[page])
                results[outcome] += 1
                label = {"revenue": "income|revenue", "expenses": "expense"}.get(
                    row["line"], row["line"]
                )
                assert re.search(rf"(?:{label})[^\d]{{0,180}}$", context, re.I), (
                    file,
                    page,
                    row["line"],
                )
                if row["status"] == "arithmetic conflict":
                    assert outcome == "literal"
    assert results == {"literal": 1700, "format": 7, "unscored": 33}


def test_comparisons_preserve_hidden_and_printed_changes():
    rows = read(ARCHIVE / "revisions.csv")
    assert len(rows) == 1595
    outcomes = Counter()
    for row in rows:
        if not row["revision"]:
            assert row["finding"] == "held reading"
            continue
        revision = Decimal(row["revision"])
        assert Decimal(row["b"]) - Decimal(row["a"]) == revision
        outcomes["printed" if revision else "hidden" if Decimal(row["base_change"] or 0) else "none"] += 1
    assert (outcomes["printed"], outcomes["hidden"]) == (109, 20)


def test_reconciliation_counts():
    gaps = read(ARCHIVE / "gap_review.csv")
    assert len(gaps) == 244
    assert sum(gap["assessment"] == "all flagged amounts reconcile" for gap in gaps) == 111
    verified = [row for row in read(ARCHIVE / "reconciliation.csv") if row["result"].startswith("verified")]
    assert len(verified) == 144


def test_summary_and_conflict_tables():
    verify_pdf(SUMMARIES)
    rows = read(SUMMARIES / "summary_lines.csv")
    assert len(rows) == 1740
    assert sum(bool(row["residual"] and Decimal(row["residual"])) for row in rows) == 56
    assert len(read(SUMMARIES / "change_traces.csv")) == 39
    assert sum(int(row["flagged_columns"]) for row in read(SUMMARIES / "balance_traces.csv")) == 28


def test_revision_amounts():
    rows = read(TRACES / "revisions.csv")
    assert len(rows) == 117
    for row in rows:
        assert Decimal(row["reprint"]) - Decimal(row["original"]) == Decimal(row["delta"]) != 0


def test_repeat_classification_across_reports():
    rows = read(SUMMARIES / "summary_lines.csv")
    lookup = {(row["town"], int(row["year"]), row["line"]): row for row in rows}
    repeated = set()
    outcomes = Counter()
    for (town, year, line), row in lookup.items():
        if row["status"] != "arithmetic conflict":
            continue
        prior = lookup.get((town, year - 1, line))
        if not prior or not prior["change"]:
            result = "unavailable"
        elif Decimal(prior["change"]) != Decimal(row["change"]):
            result = "different"
        else:
            assert Decimal(prior["current"]) - Decimal(prior["prior"]) == Decimal(row["change"]) != 0
            repeated.add((town, str(year)))
            result = "repeated"
        assert row["repeat"] == str(result == "repeated")
        outcomes[result] += 1
    assert outcomes == {"unavailable": 5, "different": 23, "repeated": 11}
    assert len(repeated) == 4
