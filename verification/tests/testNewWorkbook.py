import hashlib

import pytest
from openpyxl import Workbook

from sampaguita.clues import newWorkbook

POSITION = [
    ("Municipality of Sta. Example",),
    ("Province of Sample",),
    ("Statement of Financial Position",),
    ("As of December 31, 2031",),
    (None, 2031, 2030),
    ("Cash and Cash Equivalents", 1_250_000.50, 1_000_000),
    ("Receivables", 750_000, 500_000),
    ("Inventories", 200_000, 100_000),
    ("Total Current Assets", 2_200_000.50, 1_600_000),
]
PERFORMANCE = [
    ("Municipality of Sta. Example",),
    ("Statement of Financial Performance",),
    ("For the Year Ended December 31, 2031",),
    (None, 2031, 2030),
    ("Tax Revenue", 900_000, 800_000),
    ("Total Revenue", 900_000, 800_000),
]


def save(path, *pages):
    book = Workbook()
    book.remove(book.active)
    for position, rows in enumerate(pages):
        sheet = book.create_sheet(f"Page {position + 1}")
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def test_town_and_year_come_from_the_titles(tmp_path):
    found = newWorkbook.read_workbook(save(tmp_path / "new.xlsx", POSITION, PERFORMANCE), known=[("Sample", "Santa Example")])
    assert found["report"] == ("Sample", "Santa Example", 2031)
    assert [page["statement"] for page in found["pages"]] == ["position", "performance"]
    assert all(page["misread"] == 0 and page["figures"] for page in found["pages"])
    assert {figure["amount"] for figure in found["figures"] if figure["line"] == "cash and cash equivalents"} == {1_250_000.5, 1_000_000.0}


@pytest.mark.parametrize(
    ("title", "place"),
    [
        ("Municipality of Sample, Province", ("Sample", "Province")),
        ("MUNICIPALITY OF SAMPLE Province of NORTH", ("SAMPLE", "NORTH")),
        ("Sample City", ("Sample City", "")),
        ("City Government of Sample", ("Sample", "")),
        ("Sample, North Province", ("Sample", "North Province")),
        ("For the year ended December 31, 2031", ("", "")),
    ],
)
def test_the_town_is_read_from_many_kinds_of_titles(title, place):
    sheet = dict(sheet="Page", rows=[dict(row="1", cells=[dict(address="A1", type="s", value=title)])])
    assert newWorkbook.printed_place([sheet]) == place


def test_an_unclear_province_is_asked_for():
    known = [("North", "Sample"), ("South", "Sample"), ("North", "Single")]
    assert newWorkbook.settle_place("SAMPLE", "south", known) == ("South", "Sample")
    assert newWorkbook.settle_place("Single", "", known) == ("North", "Single")
    assert newWorkbook.settle_place("SINGLE", "WEST", known) == ("West", "Single")
    with pytest.raises(newWorkbook.Unreadable, match="--province"):
        newWorkbook.settle_place("Sample", "", known)


def test_what_the_person_says_wins(tmp_path):
    found = newWorkbook.read_workbook(save(tmp_path / "new.xlsx", POSITION), town="Elsewhere", province="Other", year=2030)
    assert found["report"] == ("Other", "Elsewhere", 2030)


def test_a_downloaded_workbook_takes_its_place_from_the_index(tmp_path, monkeypatch):
    path = save(tmp_path / "known.xlsx", POSITION)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(newWorkbook, "downloaded", lambda: {digest: ("Alcala", "Cagayan", 2025)})
    known = [("Cagayan", "Alcala"), ("Pangasinan", "Alcala")]
    assert newWorkbook.read_workbook(path, known)["report"] == ("Cagayan", "Alcala", 2025)
    assert newWorkbook.read_workbook(path, known, town="Elsewhere", province="Other", year=2030)["report"] == ("Other", "Elsewhere", 2030)


def test_a_sheet_without_a_title_is_known_by_its_totals(tmp_path):
    untitled = [
        ("Municipality of Sample",),
        ("As of December 31, 2031",),
        (None, 2031, 2030),
        ("Total Assets", 9_000_000, 8_000_000),
        ("Total Liabilities", 2_500_000, 2_000_000),
        ("Government Equity", 6_500_000, 6_000_000),
    ]
    found = newWorkbook.read_workbook(save(tmp_path / "proved.xlsx", untitled))
    assert [(page["statement"], page["untitled"]) for page in found["pages"]] == [("position", True)]
    unproved = [*untitled[:-1], ("Government Equity", 6_400_000, 5_000_000)]
    for name, pages in (("unproved", [unproved]), ("two funds", [untitled, untitled])):
        found = newWorkbook.read_workbook(save(tmp_path / f"{name}.xlsx", *pages))
        assert all(page["statement"] == "schedule" and not page["untitled"] for page in found["pages"])


def test_a_total_that_does_not_add_up_is_found(tmp_path):
    wrong = [("Total Current Assets", 2_900_000.50, 1_600_000) if row[0] == "Total Current Assets" else row for row in POSITION]
    assert newWorkbook.read_workbook(save(tmp_path / "right.xlsx", POSITION))["broken"] == []
    broken = newWorkbook.read_workbook(save(tmp_path / "wrong.xlsx", wrong))["broken"]
    assert [record["failed"][0]["gap"] for record in broken] == [700_000]


def test_unreadable_files_say_why(tmp_path):
    (tmp_path / "notes.xlsx").write_text("hello")
    untitled = save(tmp_path / "untitled.xlsx", [row for row in POSITION if row[0] != "Municipality of Sta. Example"])
    for path, reason in (("none.xlsx", "no such file"), ("notes.xlsx", "not an Excel"), (untitled.name, "--town"), ("Phase4-Inputs/a.xlsx", "sealed")):
        with pytest.raises(newWorkbook.Unreadable, match=reason):
            newWorkbook.read_workbook(tmp_path / path)


def test_alone_it_says_it_cannot_tell(tmp_path):
    records, _, missing = newWorkbook.analyse([save(tmp_path / "new.xlsx", POSITION, PERFORMANCE)], known=[])
    assert [record["level"] for record in records] == ["Can't Tell"]
    assert "could not be compared" in missing[0]


def test_an_amount_the_second_reader_denies_is_left_out():
    figures = [dict(cell="B2", amount="100.00"), dict(cell="B3", amount="200.00")]
    agreed, misread = newWorkbook.read_twice(figures, {"B2": 100, "B3": 250})
    assert [figure["cell"] for figure in agreed] == ["B2"] and misread == 1
