import pytest

from sampaguita.core.shared import ARCHIVE, read
from verification.packages.verifyExtraction import assigned, printed, statistics, verify


def test_visual_negative_controls():
    visualCheck = read(ARCHIVE / "visual_checks.csv")[0]
    assert printed(visualCheck)
    assert not printed(visualCheck | {"parsed_change": "0.00"})
    assert not printed(visualCheck | {"parsed_page": "23"})
    assert assigned(visualCheck | {"parsed_current": visualCheck["right"], "parsed_prior": visualCheck["left"]}) == "differs"
    assert assigned(visualCheck | {"parsed_current": "", "parsed_prior": ""}) == "held"


def test_archive_source_checks():
    stats = statistics(ARCHIVE)
    assert stats["Printed page and three amounts"] == (60, 60)
    assert stats["Year assignments matching visible headers"] == (58, 60)
    assert stats["Sample held for review"] == (2, 60)
    assert stats["Same direct rounding of XML and workbook reader"] == (2289, 2289)
    assert stats["Displayed amount matches direct cell rounding"] == (2285, 2289)


def test_reject_changed_package(tmp_path):
    (tmp_path / "SHA256SUMS.txt").write_text("abc  data.csv")
    (tmp_path / "data.csv").write_text("changed")
    with pytest.raises(ValueError, match="Checksum failed"):
        verify(tmp_path)
