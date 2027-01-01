import re
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium

from sampaguita.core.shared import DATA, read, sha
from sampaguita.website.townFigures import web_name

PICTURES = Path("website/src/assets/pages")
SCALE = 2.4
STRIP_SCALE = 3
HEADER_REACH = 60
HEADING_LINE = 14
AMOUNT = re.compile(r"P?\(?[\d,]+\.\d{2}\)?")


def executive_summaries():
    documents = read(DATA / "finances/documents.csv")
    return [document for document in documents if document["kind"] == "executive_summary" and document["source_url"]]


def _checked_file(town, year):
    document = next(document for document in executive_summaries() if (document["town"], int(document["fiscal_year"])) == (town, year))
    path = DATA / document["file"]
    if sha(path) != document["sha256"]:
        raise SystemExit(f"{path.name} is not the file named in documents.csv.")
    return path


def _picture_name(town, year, part):
    return f"{web_name(town)}-executive-summary-{year}-{part}.webp"


def _place(box, frame):
    left, top, right, bottom = frame
    return dict(
        x=round(100 * (box[0] - left) / (right - left), 3),
        y=round(100 * (box[1] - top) / (bottom - top), 3),
        width=round(100 * (box[2] - box[0]) / (right - left), 3),
        height=round(100 * (box[3] - box[1]) / (bottom - top), 3),
    )


def _around(words):
    return (min(word["x0"] for word in words), min(word["top"] for word in words), max(word["x1"] for word in words), max(word["bottom"] for word in words))


def printed_line(words, caption):
    size = len(caption.split())
    for amount in (word for word in words if AMOUNT.fullmatch(word["text"])):
        line = [word for word in words if abs(word["top"] - amount["top"]) < 3]
        amounts = [word for word in line if AMOUNT.fullmatch(word["text"])]
        names = [word for word in line if word["x1"] <= amounts[0]["x0"]][-size:]
        if len(amounts) > 1 and " ".join(word["text"] for word in names) == caption:
            return names, amounts
    raise SystemExit(f"The PDF page prints no line named {caption!r}.")


def _value(word):
    return word["text"].strip("P()").replace(",", "")


def _words(path, pageNumber):
    with pdfplumber.open(path) as layout:
        page = layout.pages[pageNumber - 1]
        return page.extract_words(x_tolerance=2, y_tolerance=3), (0, 0, page.width, page.height)


def _save(path, pageNumber, scale, name, box=None):
    picture = pdfium.PdfDocument(path)[pageNumber - 1].render(scale=scale).to_pil().convert("L")
    PICTURES.mkdir(parents=True, exist_ok=True)
    (picture.crop([round(edge * scale) for edge in box]) if box else picture).save(PICTURES / name, quality=72, method=6)


def pdf_page(town, year, pageNumber, captions):
    path = _checked_file(town, year)
    words, page = _words(path, pageNumber)
    name = _picture_name(town, year, f"page-{pageNumber}")
    _save(path, pageNumber, SCALE, name)
    figures = []
    for caption in captions:
        names, amounts = printed_line(words, caption)
        figures.append(dict(caption=caption, value=_value(amounts[0]), place=_place(_around([*names, amounts[0]]), page)))
    return dict(picture=name, page=pageNumber, width=float(page[2]), height=float(page[3]), figures=figures)


def printed_values(town, reportYear, pageNumber, column, captions):
    words, _ = _words(_checked_file(town, reportYear), pageNumber)
    return {caption: _value(printed_line(words, caption)[1][column]) for caption in captions}


def report_strip(town, reportYear, pageNumber, column, captions, marked):
    path = _checked_file(town, reportYear)
    words, _ = _words(path, pageNumber)
    lines = {caption: printed_line(words, caption) for caption in captions}
    left, top, right, bottom = _around([word for line in lines.values() for side in line for word in side])
    heading = [word["top"] for word in words if word["text"] == str(reportYear) and 0 < top - word["top"] < HEADER_REACH]
    above = min(heading, default=top)
    start = min(word["top"] for word in words if above - HEADING_LINE < word["top"] <= above and word["x1"] > left)
    frame = (left - 6, start - 3, right + 6, bottom + 2)
    name = _picture_name(town, reportYear, "financial-position")
    _save(path, pageNumber, STRIP_SCALE, name, frame)
    return dict(
        report=reportYear,
        picture=name,
        page=pageNumber,
        mark=_place(_around([lines[marked][1][column]]), frame),
    )
