"""Check selected workbook readings, archive examples and the limits of transfer evidence."""

from decimal import Decimal

from openpyxl import load_workbook

from sampaguita.accounting.fundReview import ROOT, audit, figure, verdict
from sampaguita.core.shared import DATA, read


def test_source_readings():
    books = {}
    count = 0
    try:
        for row in read(ROOT / "cells.csv"):
            if row["state"] not in ("zero", "nonzero", "blank"):
                continue
            path = DATA / row["file"]
            if path not in books:
                books[path] = load_workbook(path, read_only=True, data_only=True)
            value = books[path][row["sheet"]][row["cell"]].value
            if row["state"] == "blank":
                assert value in (None, "")
            else:
                assert Decimal(str(value)).quantize(Decimal("0.01")) == Decimal(row["amount"])
            count += 1
    finally:
        for workbook in books.values():
            workbook.close()
    print(count, "independent cell readings")
    assert count > 0


def test_archive_cases():
    reports = {(row["town"], int(row["year"])): row for row in read(ROOT / "review.csv")}
    assert len(reports) == len(read(DATA / "finances/documents.csv"))
    assert reports["Rizal", 2025]["finding"] == "exact omission"
    assert reports["Tuguegarao City", 2024]["finding"] == "rounded omission lead"
    assert reports["Solana", 2022]["finding"] == "table lead"
    assert reports["Gattaran", 2020]["finding"] == "both omitted - review"
    for key in [("Gonzaga", 2024), ("Gonzaga", 2025), ("Santa Ana", 2024)]:
        assert "recorded balance" in reports[key]["audit"]
    for key in [("Iguig", 2022), ("Camalaniugan", 2025), ("Lal-Lo", 2024), ("Peñablanca", 2024)]:
        assert "omission" not in reports[key]["finding"]
    for year in (2015, 2016, 2018, 2019, 2020):
        assert reports["Calayan", year]["pair"] == "equal opposite totals"
        assert reports["Calayan", year]["finding"] == "insufficient sender evidence"
    assert reports["Baggao", 2023]["sender_state"] == "conflict"
    assert reports["Rizal", 2024]["change_matches"] == "True"
    assert reports["Rizal", 2024]["finding"] == "receipt unresolved"


def test_evidence_limits():
    def hits(passage):
        return list(audit([{"page": 1, "text": passage, "town": "X", "year": 2020, "file": "a.pdf"}]))

    rounded = hits("Unspent QRF totaling P1.234 million, was not recognized in the Trust Fund books")
    assert verdict(1_234_000, rounded) == "rounded omission lead"
    assert verdict(1_234_500, rounded) == "different amount - review"
    assert verdict(None, rounded) == "insufficient sender evidence"
    assert verdict(1_234_000, []) == "receipt unresolved"
    assert not any(
        hit["kind"] == "recorded balance"
        for hit in hits(
            "Unexpended LDRRM Fund totaling P123.00, not recorded in the Trust Liability-DRRMF"
        )
    )
    for state, amount in [("blank", ""), ("zero", Decimal(0)), ("held scope or year", "")]:
        assert figure([{"role": "sender", "state": state, "amount": amount}], "sender")[0] == state
