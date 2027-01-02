from decimal import Decimal

from sampaguita.accounting import brokenTotals
from sampaguita.core.shared import display, number
from sampaguita.model.classNames import NONE
from sampaguita.website.accountNames import ACCOUNT_NAMES
from sampaguita.website.caseReadings import statement_of
from sampaguita.website.pdfPage import pdf_page, printed_values, report_strip
from sampaguita.website.replayCases import check

POSITION = ("assets", "liabilities", "equity")
AROUND = 3


def _difference(one, other):
    return f"{abs(Decimal(one) - Decimal(other)):.2f}"


def _amount(row, year):
    cells = row["amounts"].get(year, {}).get("cells", [])
    return (cells[0]["address"], f"{display(number(cells[0])):.2f}") if len(cells) == 1 else (None, None)


def _around(outline, row):
    lines = outline.splitlines()
    place = next(place for place, line in enumerate(lines) if line.lstrip().startswith(f"r{row} "))
    return "\n".join(lines[max(0, place - AROUND) : place + AROUND + 1])


def _shown_row(row, reading, year):
    cell, value = _amount(row, year)
    answer = reading["rows"].get(str(row["row"]), dict(account=NONE, proven=False))
    return dict(
        row=row["row"],
        caption=row["caption"],
        cell=cell,
        value=value,
        earlier=_amount(row, year - 1)[1],
        model=cell and dict(account=ACCOUNT_NAMES[answer["account"]], proven=answer["proven"]),
        prompt=_around(reading["outline"], row["row"]) if cell else None,
    )


def _shown_sum(item):
    return dict(
        sum=f"{sum(part['value'] for part in item['parts']):.2f}",
        printed=f"{item['total']['value']:.2f}",
        gap=f"{abs(item['gap']):.2f}",
        holds=item["holds"],
    )


def _shown_equation(item):
    return dict(total=item["total"]["cell"], parts=[part["cell"] for part in item["parts"]], **_shown_sum(item))


def _column(label, item):
    return dict(label=label, amounts=[f"{part['value']:.2f}" for part in item["parts"]], **_shown_sum(item))


def _rows_of(item):
    return [part["row"] for part in (item["total"], *item["parts"])]


def _printed_equation(figures):
    total, *parts = (dict(value=Decimal(figure["value"]), exact=Decimal(figure["value"])) for figure in figures)
    return brokenTotals.equation("assets = liabilities + equity", total, parts, "printed on the page")


def _finding(case, block, equations, figures):
    item = next(item for item in equations if item["total"]["caption"] == case.total)
    if case.shows == "different print":
        caption, columns = figures[0]["caption"], [_column("PDF", _printed_equation(figures)), _column("Workbook", item)]
    else:
        before = next(other for other in brokenTotals.equations(block, case.year - 1) if _rows_of(other) == _rows_of(item))
        caption, columns = item["total"]["caption"], [_column(str(case.year), item), _column(str(case.year - 1), before)]
    lines = [dict(row=part["row"], caption=part["caption"]) for part in item["parts"]]
    return dict(caption=caption, row=item["total"]["row"], lines=lines, columns=columns)


def _matched(figures, rows, answers):
    for figure, account in zip(figures, POSITION, strict=True):
        (line,) = (row for row in rows if answers.get(row["row"]) == account)
        yield figure | dict(row=line["row"], gap=_difference(figure["value"], line["value"]))


def compared_years(case):
    year, reports = case.comparedYear, (case.comparedYear, case.comparedYear + 1)
    own, later = (
        printed_values(case.town, report, page, report - year, case.captions)
        for report, page in zip(reports, case.comparedPages, strict=True)
    )
    lines = [dict(caption=name, own=own[name], later=later[name], gap=_difference(own[name], later[name])) for name in case.captions]
    marked = next((line["caption"] for line in lines if Decimal(line["gap"])), case.captions[0])
    shown = case.captions[:3] if marked in case.captions[:3] else case.captions
    strips = [
        report_strip(case.town, report, page, report - year, shown, marked)
        for report, page in zip(reports, case.comparedPages, strict=True)
    ]
    return dict(year=year, marked=marked, lines=lines, reports=strips)


def statement_case(books, case, reading):
    workbook, _, _, block = statement_of(books, case)
    if reading["refused"]:
        raise SystemExit(f"{case.town} {case.year}: the model left {sorted(reading['refused'])} open. Choose another case.")
    equations = brokenTotals.equations(block, case.year)
    rows = [_shown_row(row, reading, case.year) for row in block["rows"] if row["caption"]]
    answers = {int(row): answer["account"] for row, answer in reading["rows"].items()}
    pdf = pdf_page(case.town, case.year, case.page, case.captions[:3])
    pdf["figures"] = list(_matched(pdf["figures"], rows, answers))
    content = dict(
        town=case.town,
        province=workbook["province"],
        year=case.year,
        rows=rows,
        equations=[_shown_equation(item) for item in equations],
        finding=_finding(case, block, equations, pdf["figures"]),
        pdf=pdf,
        compared=compared_years(case),
    )
    return check(case, content)
