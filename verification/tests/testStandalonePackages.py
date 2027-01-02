import shutil
from zipfile import ZipFile

import pytest

from sampaguita.core.shared import RESULTS
from verification.packageReview import PACKAGES, verify_package


@pytest.mark.parametrize("package", PACKAGES)
def test_evidence_packages_match_the_saved_files_and_prove_themselves(package):
    verify_package(package)


def test_a_changed_package_or_saved_file_is_refused(tmp_path):
    name = "revisionTraces/Sampaguita-Phase-F.zip"
    (tmp_path / name).parent.mkdir()
    shutil.copyfile(RESULTS / name, tmp_path / name)
    with ZipFile(tmp_path / name) as package:
        package.extractall(tmp_path / "revisionTraces")
    (tmp_path / "revisionTraces/revisions.csv").write_text("changed", encoding="utf8")
    with pytest.raises(ValueError, match="Changed file"):
        verify_package(name, tmp_path)
    with (tmp_path / name).open("ab") as stream:
        stream.write(b"x")
    with pytest.raises(ValueError, match="Changed package"):
        verify_package(name, tmp_path)
