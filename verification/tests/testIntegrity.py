"""Regression checks for incomplete input and output manifests."""

from zipfile import ZipFile

import pytest

from sampaguita.core.shared import TRACES, write_csv
from verification.checks.sourceCache import verify_cache
from verification.packageReview import verify_package
from verification.packages.verifyRevisionTraces import verify


@pytest.mark.parametrize("repeat", [0, 1, 2])
def test_missing_cache_record(tmp_path, monkeypatch, repeat):
    monkeypatch.chdir(tmp_path)
    manifest = tmp_path / "cache.csv"
    monkeypatch.setattr("verification.checks.sourceCache.MANIFEST", manifest)
    write_csv(manifest, [{"path": "cache/pages.jsonl", "sha256": "bad"}] * repeat, ["path", "sha256"])
    with pytest.raises(ValueError, match="Expected one checksum"):
        verify_cache()


def test_incomplete_checksum_list(tmp_path):
    (tmp_path / "SHA256SUMS.txt").write_text("", encoding="utf8")
    with pytest.raises(ValueError, match="Missing checksums"):
        verify(tmp_path)


def test_duplicated_checksum(tmp_path):
    with ZipFile(TRACES / "Sampaguita-Phase-F.zip") as package:
        first = package.read("SHA256SUMS.txt").splitlines()[0]
        name = first.split(b"  ")[1].decode()
        (tmp_path / name).write_bytes(package.read(name))
    (tmp_path / "SHA256SUMS.txt").write_bytes(first + b"\n" + first)
    with pytest.raises(ValueError, match="duplicate checksum"):
        verify(tmp_path)


def test_unexpected_archive_paths(tmp_path):
    archive = tmp_path / "invalid.zip"
    with ZipFile(archive, "w") as package:
        package.writestr("../wrong.csv", "invalid")
    with pytest.raises(ValueError, match="Unexpected"):
        verify_package(archive)
