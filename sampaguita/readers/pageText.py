"""Independent page text and word positions from the original PDFs."""

import json

import pdfplumber
import pypdfium2 as pdfium

from sampaguita.core.shared import CACHE, DATA, read, sha


def build(cache=CACHE):
    documents = read(DATA / "finances/documents.csv")
    with (cache / "pages.jsonl").open("w", encoding="utf8") as stream:
        for reportIndex, document in enumerate(documents, 1):
            path = DATA / document["file"]
            assert sha(path) == document["sha256"]
            pdf = pdfium.PdfDocument(path)
            with pdfplumber.open(path) as layout:
                assert len(layout.pages) == len(pdf)
                for pageIndex, page in enumerate(layout.pages):
                    pdfPage = pdf[pageIndex]
                    textPage = pdfPage.get_textpage()
                    raw = textPage.get_text_bounded()
                    textPage.close()
                    pdfPage.close()
                    words = (
                        [
                            [
                                round(word["x0"], 1),
                                round(word["top"], 1),
                                round(word["x1"], 1),
                                word["text"],
                            ]
                            for word in page.extract_words(x_tolerance=2, y_tolerance=3)
                        ]
                        if pageIndex < 4
                        else []
                    )
                    entry = {
                        "town": document["town"],
                        "year": int(document["fiscal_year"]),
                        "file": document["file"],
                        "sha256": document["sha256"],
                        "page": pageIndex + 1,
                        "text": raw,
                        "words": words,
                    }
                    stream.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
                    page.close()
            pdf.close()
            if reportIndex % 25 == 0:
                print(f"Read {reportIndex} of {len(documents)} PDFs", flush=True)
    print(f"Decoded {len(documents)} PDFs.")
