"""Compare Rizal's 2025 reported surplus with the source statements and prior publication."""

from contextlib import closing
from decimal import Decimal
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl import load_workbook

from sampaguita.core.shared import DATA, TRACES, read, sha


def amount(sheet, address):
    return Decimal(str(sheet[address].value)).quantize(Decimal(".01"))


def check_performance(statements, general, column, summary):
    statement = statements["Financial Performance"]

    def line(index):
        return amount(statement, f"{column}{index}")

    income, expenses, operatingSurplus = line(12), line(19), line(21)
    assistance, transfers, surplus = line(23), line(24), line(25)
    assert income == Decimal(summary["income"]) == sum(line(row) for row in range(9, 12))
    assert expenses == Decimal(summary["expense"]) == sum(line(row) for row in range(15, 19))
    assert income - expenses == operatingSurplus
    assert operatingSurplus + assistance + transfers == surplus == Decimal(summary["printed"])
    assert amount(general, column + "155") == Decimal(summary["residual"]) == -assistance - transfers
    assert amount(general, column + "153") + amount(general, column + "154") == -transfers
    assert amount(general, column + "150") == -assistance
    assert amount(statements["Changes in Equity"], column + "16") == surplus


def test_rizal_performance_bridge():
    manifest = read(DATA / "financial-statements/index.csv")

    def open_report(year, name):
        path = DATA / f"financial-statements/{year}/Rizal/{name}.xlsx"
        relativePath = path.relative_to(DATA).as_posix()
        assert any(row["file"] == relativePath and row["sha256"] == sha(path) for row in manifest)
        if year == 2025:
            with ZipFile(path) as source:
                for member in source.namelist():
                    if member.startswith("xl/worksheets/sheet") and member.endswith(".xml"):
                        assert not ElementTree.fromstring(source.read(member)).findall(".//{*}f")
        return closing(load_workbook(path, data_only=True))

    summaries = {
        (row["year"], row["side"]): row
        for row in read(TRACES / "net_checks.csv")
        if row["town"] == "Rizal"
    }
    with (
        open_report(2025, "Rizal-FS-2025") as statements,
        open_report(2025, "Rizal-Annexes-2025") as annex,
        open_report(2024, "Rizal-Annexes-2024") as previousAnnex,
        open_report(2024, "Rizal-Financial-Statements-2024") as previousStatements,
    ):
        general = annex["Annex B-1"]
        education = annex["Annex B-2"]
        statement = statements["Financial Performance"]
        check_performance(statements, general, "G", summaries["2025", "current"])
        check_performance(statements, general, "I", summaries["2025", "prior"])

        assert amount(general, "G153") == Decimal("377615.12")
        surplus = amount(statement, "G25")
        assert amount(general, "G157") + amount(education, "G43") == surplus
        assert amount(annex["Annex C-1"], "F18") + amount(annex["Annex C-2"], "F16") == surplus
        assert annex["Annex D-3"]["G9"].value is None

        previous = previousAnnex["Annex B-1"]
        published = summaries["2024", "current"]
        assert amount(previous, "G42") == Decimal(published["income"])
        assert amount(previous, "G127") + amount(previous, "G141") == Decimal(published["expense"])
        assert amount(previous, "G143") == Decimal(published["printed"])
        original = previousStatements["Financial Performance"]
        for row in (19, 25):
            difference = amount(original, f"G{row}") - amount(statement, f"I{row}")
            assert abs(difference) == Decimal("0.01")
