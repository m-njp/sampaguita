"""Check Solana's 2022 transfer against the following reports and municipal Form 8, page 1."""

from contextlib import ExitStack
from decimal import Decimal

from openpyxl import load_workbook

from sampaguita.core.shared import DATA


def amount(workbook, sheet, address):
    return Decimal(str(workbook[sheet][address].value)).quantize(Decimal("0.01"))


def test_solana_bridge():
    with ExitStack() as resources:

        def open_report(year, name="Annexes"):
            path = DATA / f"financial-statements/{year}/Solana/Solana-{name}-{year}.xlsx"
            workbook = load_workbook(path, read_only=True, data_only=True)
            resources.callback(workbook.close)
            return workbook

        annex = {year: open_report(year) for year in range(2021, 2026)}
        statements = open_report(2022, "Financial-Statements")
        transfer = amount(annex[2022], "B1", "E134")
        closing = amount(annex[2022], "A3", "D44")

        assert amount(annex[2021], "A3", "F44") == amount(annex[2022], "A3", "F44")
        assert amount(annex[2021], "B1", "F129") == amount(annex[2022], "B1", "G134")
        assert transfer == Decimal("5877939.54") == amount(annex[2023], "B1", "G126")
        assert closing == Decimal("109027.17") == amount(annex[2023], "A3", "F44")

        outgoing = amount(annex[2022], "B1", "E136")
        assert outgoing == sum(amount(annex[2022], "B1", f"E{row}") for row in range(131, 136))
        assert outgoing == -amount(statements, "Consolidated Fin Per", "E34")
        dueFrom = (
            amount(annex[2022], "A1", "D22")
            + amount(annex[2022], "A2", "E17")
            + amount(annex[2022], "A3", "D16")
        )
        dueTo = (
            amount(annex[2022], "A1", "D93")
            + amount(annex[2022], "A2", "E57")
            + amount(annex[2022], "A3", "D41")
        )
        assert dueFrom == dueTo
        receivableChange = amount(annex[2023], "A3", "D16") - amount(annex[2022], "A3", "D16")
        assert receivableChange == amount(annex[2023], "B1", "E126")

        opening = closing + transfer
        continuingAppropriations = Decimal("2456574.51")
        assert opening == Decimal("5986966.71")
        assert opening + continuingAppropriations == Decimal("8443541.22")

        for year, transferCell, subsidyCell, closingCell, expectedResidual in [
            (2023, "E126", "E120", "D44", "0"),
            (2024, "F140", "F133", "F43", "0"),
            (2025, "E142", "E135", "E44", "599998.00"),
        ]:
            incoming = amount(annex[year], "B1", transferCell)
            subsidy = amount(annex[year], "B1", subsidyCell)
            reported = amount(annex[year], "A3", closingCell)
            residual = opening + incoming - subsidy - reported
            print(
                f"Solana {year} calculated less reported balance (A3!{closingCell}) = PHP {residual:,.2f}"
            )
            assert residual == Decimal(expectedResidual)
            opening = reported
