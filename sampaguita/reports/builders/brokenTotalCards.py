"""Cards for totals that do not add up, built from results/brokenTotals/records.json."""

import json
from decimal import Decimal
from urllib.parse import quote

from sampaguita.core.shared import RESULTS
from sampaguita.reports.builders.findingWording import (
    broken_total_open,
    broken_total_proven,
    broken_total_reason,
    plain_caption,
)

RECORDS = RESULTS / "brokenTotals" / "records.json"
KIND = "Total Does Not Add Up"
FOLDERS = {"Cagayan": "../../data/towns/", "Region I": "../regionOnePanel/"}


def _same_figures(record):
    """A later report that reprints the same figures shows the same problem, so both belong on one card."""
    amounts = tuple((item["total"]["value"], item["gap"]) for item in record["failed"])
    return record["region"], record["town"], record["year"], amounts


def _source(record):
    cell = record["failed"][0]["total"]["cell"]
    label = f"{record['report_year']} FS Workbook ({record['sheet']} {cell})"
    return [label, FOLDERS[record["region"]] + quote(record["file"].replace("\\", "/"))]


def cards():
    if not RECORDS.exists():
        return []
    grouped = {}
    for record in json.loads(RECORDS.read_text(encoding="utf8"))["broken"]:
        grouped.setdefault(_same_figures(record), []).append(record)
    found = []
    for records in grouped.values():
        records.sort(key=lambda record: record["report_year"])
        first = records[0]
        item = first["failed"][0]
        printed, gap = Decimal(item["total"]["value"]), Decimal(item["gap"])
        caption = plain_caption(item["total"]["caption"])
        isCagayan = first["region"] == "Cagayan"
        found.append(
            dict(
                region="Cagayan" if isCagayan else "Region I (Unsupervised)",
                town=first["town"] if isCagayan else f"{first['town']} ({first['province']})",
                year=first["year"],
                report_year=first["report_year"],
                kind=KIND,
                title=f"{caption} Does Not Add Up",
                status="Unresolved",
                amount=str(abs(gap)),
                figures=[
                    ["Lines Added Together", str(printed - gap)],
                    [f"Printed {caption}", str(printed)],
                    ["Gap", str(gap)],
                ],
                proven=broken_total_proven(first, [record["report_year"] for record in records[1:]]),
                reason=broken_total_reason(first),
                open=broken_total_open(first),
                sources=[_source(record) for record in records],
            )
        )
    return found
