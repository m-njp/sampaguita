import json

import pdfplumber
import pypdfium2 as pdfium

from sampaguita.core.shared import CACHE, DATA, read, sha

PAGES_WITH_WORDS = 4


class UnreadablePdf(Exception):
    pass


def page_texts(path):
    try:
        with pdfium.PdfDocument(path) as pdf:
            return {number: page.get_textpage().get_text_bounded() for number, page in enumerate(pdf, 1)}
    except pdfium.PdfiumError as problem:
        raise UnreadablePdf(f"The PDF could not be opened: {problem}") from None


def pages_of(document):
    path = DATA / document["file"]
    assert sha(path) == document["sha256"]
    about = dict(town=document["town"], year=int(document["fiscal_year"]), file=document["file"], sha256=document["sha256"])
    with pdfium.PdfDocument(path) as pdf, pdfplumber.open(path) as layout:
        assert len(layout.pages) == len(pdf)
        for index, page in enumerate(layout.pages):
            pdfPage = pdf[index]
            textPage = pdfPage.get_textpage()
            text = textPage.get_text_bounded()
            textPage.close()
            pdfPage.close()
            found = page.extract_words(x_tolerance=2, y_tolerance=3) if index < PAGES_WITH_WORDS else []
            words = [[*(round(word[side], 1) for side in ("x0", "top", "x1")), word["text"]] for word in found]
            page.close()
            yield about | dict(page=index + 1, text=text, words=words)


def build(cache=CACHE):
    documents = read(DATA / "finances/documents.csv")
    with (cache / "pages.jsonl").open("w", encoding="utf8") as stream:
        for count, document in enumerate(documents, 1):
            for page in pages_of(document):
                stream.write(json.dumps(page, ensure_ascii=False, separators=(",", ":")) + "\n")
            if count % 25 == 0:
                print(f"Read {count} of {len(documents)} PDFs", flush=True)
    print(f"Decoded {len(documents)} PDFs.")
