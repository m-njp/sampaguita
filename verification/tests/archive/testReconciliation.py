from decimal import Decimal

from sampaguita.core.shared import ARCHIVE, read


def test_archive_fund_boundaries():
    transferRows = read(ARCHIVE / "transfer_rows.csv")
    stack = {
        row["cell"]: (row["scope"], row["amount"])
        for row in transferRows
        if row["town"] == "Santa Teresita"
        and row["year"] == "2018"
        and row["sheet"] == "Annex A.2-Performance Per Fund"
        and row["direction"] == "out"
        and row["period"] == "C"
    }
    assert stack == {
        "B29": ("general fund", "4393682.67"),
        "B65": ("special education fund", "0.00"),
        "B101": ("trust fund", "0.00"),
    }
    allSheets = read(ARCHIVE / "transfer_sheets.csv")
    assert {(sheet["file"], sheet["sheet"]) for sheet in allSheets} == {
        (sheet["file"], sheet["sheet"]) for sheet in read(ARCHIVE / "sheets.csv")
    }
    assert all(sheet["kind"] != "fs_workbook" or not sheet["related_statement"] for sheet in allSheets)


def test_reconciliation_denominators():
    rows = read(ARCHIVE / "reconciliation.csv")
    assert len(rows) == 2 * len(read(ARCHIVE / "reports.csv"))
    assert len(read(ARCHIVE / "gap_review.csv")) == sum(
        row["comparison"] == "document difference" for row in read(ARCHIVE / "evidence.csv")
    )
    for row in rows:
        if row["result"].startswith("verified"):
            assert row["scope"] == "consolidated"
            assert all(
                Decimal(row[field]) == 0
                for field in ("revenue_residual", "expense_residual", "workbook_residual", "pdf_residual")
            )
    checks = read(ARCHIVE / "transfer_checks.csv")
    assert checks and all(check["match"] == "True" for check in checks)
