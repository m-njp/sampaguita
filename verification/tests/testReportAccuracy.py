import re
from collections import Counter, defaultdict
from decimal import Decimal

import pypdfium2 as pdfium

from sampaguita.core.shared import DATA, SUMMARIES, read, sha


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
