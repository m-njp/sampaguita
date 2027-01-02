import json
import re
from base64 import b64encode
from hashlib import sha256

from sampaguita.clues.leads import LEVELS
from sampaguita.core.shared import RESULTS
from sampaguita.reports.builders import leadWording, newWorkbookPage, questionPage

ACCUSING = re.compile(r"\b(?:fraud|wrongdoing|illegal|stolen|corrupt|guilty|hid|fake|manipulat\w*|error)\b", re.I)
TRAP = "<script>alert(1)</script>\"'<img src=x onerror=alert(1)>"


def printed(amount, statement="performance", year=2022, reportYear=2022, caption="1. Share from National Taxes", **changes):
    return dict(
        amount=amount, statement=statement, year=year, report_year=reportYear, caption=caption, fund="all", measure="amount", file="data/a b.xlsx", sheet="S", cell="B2"
    ) | changes


def line(caption, value, cell="B1"):
    return dict(sheet=TRAP, cell=cell, caption=caption, value=value)


def broken(gap, caption, year=2022):
    failed = dict(total=line(caption, "100.00", "B9"), parts=[line(TRAP, "60.00"), line("Empty Line", "")], gap=gap)
    return dict(file="data/a b.xlsx", year=year, report_year=2022, failed=[failed], candidates=[], candidate_count=0)


def sample(*records, **changes):
    page = dict(sheet=TRAP, statement="position", figures=3, hidden=False, scaled=False, untitled=False, misread=0)
    workbook = dict(file="data/a b.xlsx", report=("Cagayan", TRAP, 2022), pages=[page], figures=[], broken=list(records))
    return dict(province="Cagayan", town=TRAP, year=2022, level="As Expected", places=[]) | changes, workbook


def test_sentences_give_both_amounts():
    clue = dict(kind="pages disagree", year=2022, printed=[printed(248_198_513, "budget"), printed(248_198_513, "cash"), printed(385_491_698)])
    assert leadWording.sentence(clue) == (
        "Share from National Taxes: ₱248.2 million on Budget Comparison and Cash Flows, but ₱385.5 million on Financial Performance."
    )
    changed = dict(kind="last year changed", printed=[printed(29_301_195, year=2021, reportYear=2021), printed(3_081_214, year=2021)])
    assert leadWording.sentence(changed) == (
        "Share from National Taxes for 2021: ₱29.3 million in the 2021 report, but ₱3.1 million in the 2022 report."
    )


def test_amounts_that_look_alike_are_written_in_full():
    assert leadWording.told_apart(1_641_000_000, 1_642_000_000) == ["₱1,641,000,000.00", "₱1,642,000,000.00"]
    assert leadWording.pesos(-2_146_826_259) == "−₱2.15 billion"


def test_labels_lose_their_numbering():
    assert leadWording.line_name("1.      Share from the National Internal Revenue Taxes (IRA)") == "Share from the National Internal Revenue Taxes (IRA)"
    assert leadWording.line_name("LESS: PERSONNEL SERVICES") == "Personnel Services"


def test_every_saved_lead_can_be_shown():
    records = json.loads((RESULTS / "whereToLook/leads.json").read_text(encoding="utf8"))
    shown = [(place, newWorkbookPage.lead(record, place)) for record in records for place in record["places"]]
    assert shown and {record["level"] for record in records} <= set(LEVELS)
    for place, lead in shown:
        assert lead["title"] and "Open " in lead["body"] and "Possible Reasons" in lead["body"]
        for text in [leadWording.sentence(clue) for clue in place["clues"]] + leadWording.reasons(place["clues"]):
            assert not ACCUSING.search(text), text


def test_a_report_without_findings_says_so_for_every_level():
    for level in newWorkbookPage.NOTHING_FOUND:
        record, workbook = sample(level=level)
        [only] = newWorkbookPage.parts_of(record, [workbook], ["Something is missing."])
        assert newWorkbookPage.NOTHING_FOUND[level] in only["body"] and "Something is missing." in only["body"]


def test_the_largest_gap_comes_first_and_names_the_column_that_printed_it():
    record, workbook = sample(broken("5.00", "Total Assets"), broken("-40.00", "Total Equity", year=2021))
    largest, smaller, read = newWorkbookPage.parts_of(record, [workbook], [])
    assert largest["title"] == "Total Equity Does Not Add Up in the 2021 Column" and largest["note"] == "₱40.00"
    assert "₱140.00" in largest["body"] and "−₱40.00" in largest["body"]
    assert smaller["title"] == "Total Assets Does Not Add Up" and "₱95.00" in smaller["body"]
    assert "Empty Line" not in largest["body"] and read["name"] == "What Was Read"


def test_only_the_scripts_of_the_page_itself_may_run(tmp_path, monkeypatch):
    monkeypatch.setattr(newWorkbookPage, "FOLDER", tmp_path)
    record, workbook = sample(broken("5.00", TRAP))
    question = dict(id="x", kind="problem", title=TRAP, place=TRAP, quote=TRAP, choices=[], all=[])
    for page in (newWorkbookPage.write([record], [workbook], [TRAP]).read_text(encoding="utf8"), questionPage.render([question])):
        assert "<script>alert" not in page and "<img" not in page
        policy = re.search(r'Content-Security-Policy" content="([^"]+)"', page)[1]
        assert policy.startswith("default-src 'none'") and "unsafe" not in policy
        own = [part.partition(f"</{tag}>")[0] for tag in ("script", "style") for part in page.split(f"<{tag}>")[1:]]
        assert len(own) >= 3
        for text in own:
            assert b64encode(sha256(text.encode()).digest()).decode() in policy
        assert not re.search(r"""<(?:script|link|iframe)[^>]+(?:src|href)=|\sstyle=|\son\w+="|url\(["']?http|\$\w+\b(?=[<"])""", page)


def test_the_page_uses_the_colors_of_the_website():
    page = questionPage.render([])
    assert "--color-action: light-dark(" in page and "initial;" not in page and "@theme" not in page
