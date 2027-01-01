"""Validate the saved dashboard, its evidence and the displayed differences."""

import json
import re
from collections import Counter
from decimal import Decimal
from urllib.parse import unquote, urlsplit

import pypdfium2 as pdfium
import pytest

from sampaguita.core.shared import DATA, RESULTS, read
from sampaguita.reports.builders.branding import asset
from sampaguita.reports.builders.findingRecords import findings
from sampaguita.reports.builders.followupNotes import prior_change_note
from sampaguita.reports.builders.fundCases import FORM_8


def test_index_matches_current_evidence():
    cases = findings()
    assert len(cases) == 186
    assert Counter(case["status"] for case in cases) == {
        "Explained": 5,
        "Inferred": 7,
        "Unresolved": 174,
    }
    page = (RESULTS / "dashboard/Findings.html").read_text(encoding="utf8")
    payload = page.split('<script type="application/json" id="records">', 1)[1].split("</script>", 1)[0]
    shown = Counter((case["town"], case["year"], case["title"], case["amount"]) for case in json.loads(payload))
    assert not Counter((case["town"], case["year"], case["title"], case["amount"]) for case in cases) - shown
    assert Counter(case["kind"] for case in cases) == {
        "Revision": 117,
        "Balance": 22,
        "Printed Change": 39,
        "Net Income": 4,
        "Fund Transfer": 4,
    }
    for case in cases:
        assert case["town"] and case["proven"] and case["open"] and case["sources"]
        assert case["status"] in {"Explained", "Inferred", "Unresolved"}
        assert bool(case["reason"]) == (case["status"] == "Inferred")


def test_differences_recompute_to_the_centavo():
    for case in findings():
        if case["kind"] == "Fund Transfer":
            continue
        figures = [Decimal(value) for _, value in case["figures"]]
        if case["kind"] == "Revision":
            original, reprint, signed = figures
            delta = reprint - original
            assert delta == signed
        elif case["kind"] == "Printed Change":
            current, prior, calculated, printed = figures[:4]
            assert current - prior == calculated
            delta = calculated - printed
        elif case["kind"] == "Balance":
            assets, liabilities, equity = figures
            delta = assets - liabilities - equity
        else:
            operating, first, second, printed = figures
            assert operating + first + second == printed
            delta = operating - printed
        assert abs(delta) == Decimal(case["amount"]) > 0


def test_distinct_findings_and_unknown_amounts():
    cases = findings()
    rizal = [case for case in cases if (case["town"], case["year"]) == ("Rizal", 2025)]
    [transfer] = [case for case in rizal if case["kind"] == "Fund Transfer"]
    [income] = [case for case in rizal if case["kind"] == "Net Income"]
    assert transfer["amount"] == income["amount"] == "377615.12"
    assert transfer["flow"] == ["Recorded", "Omitted"]
    assert income["figures"][1][1] == "0.00"
    [unknown] = [case for case in cases if case["amount"] is None]
    assert (unknown["town"], unknown["year"], unknown["status"]) == ("Gattaran", 2020, "Unresolved")
    assert unknown["flow"] == ["Omitted", "Omitted"]
    assert any(case["year"] == 2013 and "2014 Summary" in case["sources"][0][0] for case in cases)


def test_revisions_distinguish_fiscal_year_from_publication_year():
    revisions = {
        (case["year"], case["title"]): case
        for case in findings()
        if case["town"] == "Aparri" and case["kind"] == "Revision"
    }
    for year, accounts, phrase in [
        (2019, ["Assets", "Liabilities"], "2020 report raised 2019 assets and liabilities"),
        (2016, ["Liabilities", "Equity"], "2017 report revised 2016 liabilities and equity"),
    ]:
        pair = [revisions[year, "Revised " + account] for account in accounts]
        assert all(phrase in case["proven"] for case in pair)
        assert pair[0]["amount"] == pair[1]["amount"]
    for account in ("Income", "Expenses"):
        assert "liabilities and equity" not in revisions[2016, "Revised " + account]["proven"]


def test_evidence_links():
    pageCounts = {}
    cases = findings()
    assert sum(len(case["sources"]) for case in cases) == 413
    for case in cases:
        for label, link in case["sources"]:
            if link == FORM_8:
                assert case["town"] == "Solana" and case["year"] == 2022
                continue
            urlParts = urlsplit(link)
            path = (RESULTS / unquote(urlParts.path)).resolve()
            assert not urlParts.scheme and not urlParts.netloc
            assert path.is_relative_to(DATA.resolve()) and path.is_file()
            if path.suffix.lower() == ".pdf":
                assert re.fullmatch(r"page=[1-9]\d*", urlParts.fragment)
                if path not in pageCounts:
                    with pdfium.PdfDocument(path) as document:
                        pageCounts[path] = len(document)
                assert int(urlParts.fragment[5:]) <= pageCounts[path]
                assert label.endswith("p. " + urlParts.fragment.removeprefix("page="))
            else:
                assert path.suffix.lower() == ".xlsx" and re.search(r"\b[A-Z]+\d+\b", label)


def test_dashboard_is_self_contained():
    dashboard = RESULTS / "dashboard"
    pages = sorted(dashboard.glob("*.html"))
    assert {page.name for page in pages} >= {"index.html", "Findings.html", "Profile.html", "Extraction.html"}
    for page in pages:
        content = page.read_text(encoding="utf8")
        assert content.count('id="theme"') == 1 and content.count("<h1") == 1
        assert asset("sampaguita.svg") in content and asset("theme.js") in content
        assert "<script src=" not in content and '<link rel="stylesheet"' not in content
        for link in re.findall(r'href="([^"#?:]+\.html)', content):
            target = (dashboard / link).resolve()
            assert target.parent == dashboard.resolve() and target.is_file(), (page.name, link)
    assert not [page for page in RESULTS.glob("*.html")], "report pages belong in results/dashboard"


def test_repeat_notes_only_for_matching_prior_changes():
    changes = read(RESULTS / "publishedSummaries/change_traces.csv")
    dashboard = {
        (savedFinding["town"], str(savedFinding["year"]), savedFinding["title"].split()[-1].lower()): savedFinding
        for savedFinding in findings()
        if savedFinding["kind"] == "Printed Change"
    }
    outcomes = Counter()
    for row in changes:
        account = "income" if row["line"] == "revenue" else row["line"]
        finding = dashboard.pop((row["town"], row["year"], account))
        if not row["previous_file"]:
            phrase = "archive has no"
        elif not row["previous_change"]:
            phrase = "change could not be read reliably"
        elif Decimal(row["change"]) != Decimal(row["previous_change"]):
            phrase = "printed a different change"
        else:
            phrase = "same increase or decrease"
        outcomes[phrase] += 1
        assert phrase in finding["proven"]
        assert (phrase == "same increase or decrease") == (row["repeat"] == "True")
    assert not dashboard
    assert outcomes == {
        "archive has no": 4,
        "change could not be read reliably": 1,
        "printed a different change": 23,
        "same increase or decrease": 11,
    }


def test_prior_change_requires_an_explicit_flag_and_evidence():
    prior = {
        "year": "2025",
        "previous_file": "source.pdf",
        "previous_page": "4",
        "change": "30",
        "previous_change": "35",
    }
    assert prior_change_note(prior | {"repeat": False}) == prior_change_note(prior | {"repeat": "False"})
    for bad in ("invalid", "", True, "True"):
        with pytest.raises(ValueError):
            prior_change_note(prior | {"repeat": bad})
    with pytest.raises(ValueError):
        prior_change_note(prior | {"previous_change": "30", "previous_page": "", "repeat": "True"})
