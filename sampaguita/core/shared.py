"""Shared paths, source readings and centavo arithmetic."""

import csv
import hashlib
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

CACHE = Path("cache")
RESULTS = Path("results")
ARCHIVE = RESULTS / "extractionArchive"
SUMMARIES = RESULTS / "publishedSummaries"
TRACES = RESULTS / "revisionTraces"
DATA = Path("data/towns")


def sha(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def read(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def save(name, rows, fields=(), *, folder=None):
    write_csv((folder or ARCHIVE) / (name + ".csv"), rows, fields)


def write_csv(path, rows, fields=()):
    with path.open("w", encoding="utf8", newline="") as stream:
        columns = list(dict.fromkeys(key for row in rows for key in row)) or fields
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def tabs():
    with (CACHE / "sheets.jsonl").open(encoding="utf8") as stream:
        for line in stream:
            yield json.loads(line)


def span_columns(mergedRange):
    from openpyxl.utils.cell import get_column_letter, range_boundaries

    left, _, right, _ = range_boundaries(mergedRange)
    return {get_column_letter(columnNumber) for columnNumber in range(left, right + 1)}


def money(value):
    return Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def display(raw):
    if abs(Decimal(str(raw))) >= Decimal("1e13"):
        return money(raw)
    return money(Decimal(format(float(raw), ".15g")))


def number(cell):
    if cell is None or cell["type"] == "e" or not (cell.get("value") or "").strip():
        return None
    value = cell["value"].strip()
    if cell["type"] == "n":
        return Decimal(value)
    if cell["type"] not in ("s", "inlineStr", "str"):
        return None
    value = re.sub(r"^(?:PHP|P=?|₱)\s*", "", value, flags=re.IGNORECASE)
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = re.sub(r"^(?:PHP|P=?|₱)\s*", "", value[1:-1].strip(), flags=re.IGNORECASE)
    if not re.fullmatch(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}", value) or (
        negative and value.startswith("-")
    ):
        return None
    return Decimal(value.replace(",", "")) * (-1 if negative else 1)


def scaled(text):
    """True when a heading says the figures are in thousands, millions or billions."""
    return bool(
        re.search(
            r"(?i)(?<![\d,.])['’‘`]\s*000(?:['’]?s)?\b|(?<![\d,.])\b000(?:['’]?s)?\s*\)?\s*omitted\b|\bp\s*['’]?\s*000\b|"
            r"\b(?:in|php|pesos?)\s+(?:(?:philippine\s+)?pesos?[\s,]+|php\s+)?(?:thousands?|millions?|billions?)\b|(?:php|₱|pesos?)\s*['’]?\s*000\b",
            text,
        )
    )
