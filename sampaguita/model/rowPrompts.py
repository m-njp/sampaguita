"""One structured neighbourhood prompt per statement row, built from the cascade IR."""

import re

from sampaguita.core.shared import display, number

ROLE_TEXT = {
    "position": "statement of financial position",
    "performance": "statement of financial performance",
}
CONTEXT = 2
WIDTH = 120
STATEMENT_LINE = re.compile(r"(?m)^Statement: .*$")
SECTION_LINE = re.compile(r"(?m)^Section: .*$")


def _has_amount(row):
    return any(amount["cells"] for amount in row["amounts"].values())


def _neighbor(row):
    tag = "[amount]" if _has_amount(row) else "[text-only]"
    return f"{_caption(row)} {tag}"


def mask_section(promptText):
    return SECTION_LINE.sub("Section: unknown", promptText, count=1)


def mask_statement_and_section(promptText):
    out = STATEMENT_LINE.sub("Statement: unknown", promptText, count=1)
    return SECTION_LINE.sub("Section: unknown", out, count=1)


def _value(row, year):
    cells = row["amounts"].get(year, {}).get("cells", [])
    return display(number(cells[0])) if len(cells) == 1 else None


def _main_year(block, row):
    return next((year for year in block["axes"] if _value(row, year) is not None), None)


def _caption(row):
    text = " ".join((row.get("scrubbed") or row["caption"] or "").split()) or "(no caption)"
    return text if len(text) <= WIDTH else text[: WIDTH - 3] + "..."


def magnitude(block, row):
    year = _main_year(block, row)
    if year is None:
        return "no single amount"
    values = [value for row in block["rows"] if (value := _value(row, year)) is not None]
    value = _value(row, year)
    peak = max((abs(value) for value in values), default=0)
    rank = 1 + sum(abs(otherValue) > abs(value) for otherValue in values)
    share = 0 if not peak else round(100 * abs(value) / peak)
    sign = "zero" if value == 0 else "negative" if value < 0 else "positive"
    same = value != 0 and sum(otherValue == value for otherValue in values) > 1
    out = f"rank {rank} of {len(values)}, {share}% of block maximum, {sign}"
    return out + (", equals another row" if same else "")


def level(block, row):
    year = _main_year(block, row)
    level = row["levels"].get(year, {}) if year is not None else {}
    kind = level.get("level") or "header"
    children = len(level.get("children", []))
    return f"{kind}, {children} children" if kind in ("total", "difference") else kind


def prompt(block, row, tagNeighbors=True):
    rows = [candidateRow for candidateRow in block["rows"] if candidateRow["caption"] or candidateRow["id"] == row["id"]]
    rowPosition = next(position for position, candidateRow in enumerate(rows) if candidateRow["id"] == row["id"])
    formatNeighbor = _neighbor if tagNeighbors else _caption
    before = [formatNeighbor(contextRow) for contextRow in rows[max(0, rowPosition - CONTEXT) : rowPosition]]
    after = [formatNeighbor(contextRow) for contextRow in rows[rowPosition + 1 : rowPosition + 1 + CONTEXT]]
    section = row["section"] or "unknown"
    if row["subsection"]:
        section += f" / {row['subsection']}"
    lines = [
        f"Statement: {ROLE_TEXT.get(block['role'], block['role'])}",
        f"Section: {section}" + (" (combined total row)" if row["combined"] else ""),
        f"Level: {level(block, row)}",
        f"Magnitude: {magnitude(block, row)}",
        "Above: " + (" | ".join(before) or "(start of statement)"),
        f"Row: {_caption(row)}",
        "Below: " + (" | ".join(after) or "(end of statement)"),
        "Which face-statement line is this row?",
    ]
    return "\n".join(lines)
