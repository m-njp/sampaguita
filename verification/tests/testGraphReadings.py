import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from sampaguita.clues import graphReadings, newWorkbook
from sampaguita.commands import lookHere
from sampaguita.core.auditHarness import SYMBOLIC
from sampaguita.model import localLlm
from sampaguita.reports.builders import newWorkbookPage

RECORD = dict(province="Cagayan", town="Sample", year=2031, level="As Expected", places=[])
LINE = dict(book="b", sheet="BS", row="9", caption="Money in the bank", label="cash", file="data/a b.xlsx", province="Cagayan", town="Sample", year=2031)
WORKBOOK = dict(file="data/a b.xlsx", report=("Cagayan", "Sample", 2031), figures=[], broken=[], pages=[])


def test_a_suggestion_changes_nothing_else_on_the_page():
    plain = newWorkbookPage.parts_of(RECORD, [WORKBOOK], [])
    suggestion, *others = newWorkbookPage.parts_of(RECORD, [WORKBOOK | dict(likely=[LINE])], [])
    assert others == plain
    assert suggestion["name"] == "Likely Meanings"
    for text in ("Money in the bank", "Cash and cash equivalents", "BS, row 9", "a%20b.xlsx"):
        assert text in suggestion["body"]


@pytest.fixture
def known(tmp_path, monkeypatch):
    books = [(dict(book_sha=name), [], 2031) for name in ("one", "two", "three")]
    monkeypatch.setattr(graphReadings, "FOLDER", tmp_path)
    monkeypatch.setattr(graphReadings, "OUT", tmp_path / "likelyMeanings.json")
    monkeypatch.setattr(graphReadings, "pool_books", lambda: books)
    monkeypatch.setattr(graphReadings, "reports", lambda: {"one": dict(town="Sample")})
    monkeypatch.setattr(graphReadings, "read_book", lambda server, workbook, *_: dict(book=workbook["book_sha"], likely=[dict(book=workbook["book_sha"], label="cash")]))
    return tmp_path


def test_known_workbooks_are_read_once_and_a_later_run_goes_on(known):
    server = SimpleNamespace(settings={})
    assert graphReadings.save() is None
    assert len(list(graphReadings.read_known(server, most=2))) == 2
    assert [book[0]["book_sha"] for book in graphReadings.unread_books()] == ["three"]
    assert len(list(graphReadings.read_known(server))) == 1 and not graphReadings.unread_books()
    assert graphReadings.save() == [dict(book="one", label="cash", town="Sample")]
    assert json.loads((known / "likelyMeanings.json").read_text(encoding="utf8")) == graphReadings.save()


@pytest.fixture
def analysed(monkeypatch, tmp_path):
    seen = []

    def analyse(files, town, province, year, server=None):
        seen.append(server)
        return [], [WORKBOOK | dict(lines=[], slips=[])], []

    monkeypatch.setattr(newWorkbook, "analyse", analyse)
    monkeypatch.setattr(newWorkbookPage, "write", lambda *parts: tmp_path / "page.html")
    return seen


def test_analyse_asks_the_graph_engine_unless_told_otherwise(analysed, monkeypatch, capsys):
    monkeypatch.setattr(localLlm, "LocalServer", lambda **changes: nullcontext("the model"))
    lookHere.analyse(["book.xlsx"])
    lookHere.analyse(["book.xlsx", "--engine", "rules"])
    assert analysed == ["the model", None]
    assert SYMBOLIC in capsys.readouterr().out


def test_a_missing_model_stops_the_reading_and_names_the_way_out(analysed, monkeypatch):
    def unavailable(**changes):
        raise localLlm.ModelUnavailable("The model is missing.")

    monkeypatch.setattr(localLlm, "LocalServer", unavailable)
    with pytest.raises(SystemExit, match="(?s)missing.*--engine rules"):
        lookHere.analyse(["book.xlsx"])
    assert not analysed
