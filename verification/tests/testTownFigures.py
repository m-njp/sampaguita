import pytest

from sampaguita.website.townFigures import transfers_only

TRANSFER = dict(caption="Transfers, Assistance and Subsidy To", sign=1, amount=120.0)
NET = dict(caption="Net Financial Assistance/Subsidy", sign=1, amount=90.0)
OTHER = dict(caption="Other Income", sign=1, amount=120.0)


@pytest.mark.parametrize(
    "own,later,workbooks,ownTerms,laterTerms,expected",
    [
        ("700.00", "820.00", ("700.00", "700.00"), [], [TRANSFER], True),
        ("820.00", "700.00", ("700.00", ""), [TRANSFER], [], True),
        ("790.00", "820.00", ("700.00", "700.00"), [NET], [TRANSFER], True),
        ("700.00", "820.00", ("700.00", "700.00"), [], [OTHER], False),
        ("700.00", "821.00", ("700.00", "700.00"), [], [TRANSFER], False),
        ("700.00", "820.00", ("710.00", "690.00"), [], [TRANSFER], False),
        ("700.00", "820.00", ("", ""), [], [TRANSFER], False),
    ],
)
def test_only_transfers_changed_when_they_explain_both_reports(own, later, workbooks, ownTerms, laterTerms, expected):
    assert transfers_only(own, later, workbooks, ownTerms, laterTerms) is expected
