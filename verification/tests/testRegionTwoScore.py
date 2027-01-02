from decimal import Decimal

import pytest

from verification.checks.regionTwoScore import BLANK, BOTH, OTHER, SAME, WITH_TRANSFERS, verdict

NAMED = dict(expense=Decimal(700), transfer_out=Decimal(-120))


@pytest.mark.parametrize(
    "amounts,printed,inWorkbook,expected",
    [
        (NAMED, "700.40", "", SAME),
        (NAMED, "820.00", "700.00", WITH_TRANSFERS),
        (NAMED, "900.00", "700.00", BOTH),
        (NAMED, "900.00", "800.00", OTHER),
        (NAMED, "900.00", "", OTHER),
        (dict(transfer_out=Decimal(-120)), "820.00", "700.00", BLANK),
    ],
)
def test_a_total_is_compared_with_the_printed_summary(amounts, printed, inWorkbook, expected):
    assert verdict(amounts, dict(line="expenses", current=printed, book_current=inWorkbook)) == expected
