"""Bringing in COA files and model weights by hash, and refusing to share private files."""

import hashlib
import io
import zipfile

import pytest

from sampaguita.commands import downloads
from verification.checks.publicFiles import LIMIT, file_problems


def digest(content):
    return hashlib.sha256(content).hexdigest()


def zipped(**members):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return stream.getvalue()


def test_downloads_are_filed_by_hash_and_never_overwrite(tmp_path):
    folder = tmp_path / "downloads"
    folder.mkdir()
    (folder / "any name.pdf").write_bytes(b"summary")
    (folder / "report.zip").write_bytes(zipped(inner=zipped(book=b"workbook"), other=b"changed bytes"))
    contents = dict(summary=b"summary", book=b"workbook", changed=b"original bytes", kept=b"kept")
    records = [dict(target=tmp_path / "data" / name, sha256=digest(content)) for name, content in contents.items()]
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "kept").write_bytes(b"already here")
    saved = downloads.file_downloads(records, folder)
    assert {path.name for path in saved} == {"summary", "book"}
    assert (tmp_path / "data" / "book").read_bytes() == b"workbook"
    assert (tmp_path / "data" / "kept").read_bytes() == b"already here"
    assert not (tmp_path / "data" / "changed").exists()


def test_every_recorded_file_has_a_coa_link_and_stays_in_its_folder():
    records = [*downloads.town_files(), *downloads.region_one_files()]
    assert len(records) == 868 + 68
    for record in records:
        assert record["url"].startswith("https://www.coa.gov.ph/"), record
        assert len(record["sha256"]) == 64 and ".." not in record["target"].parts, record


def test_weights_with_another_hash_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "open_url", lambda url: io.BytesIO(b"weights"))
    target = tmp_path / "model.safetensors"
    with pytest.raises(SystemExit, match="does not match"):
        downloads.fetch_model_file("address", target, digest(b"other weights"))
    assert not list(tmp_path.iterdir())
    downloads.fetch_model_file("address", target, digest(b"weights"))
    assert target.read_bytes() == b"weights"


@pytest.mark.parametrize(
    "name, content",
    [
        ("CLAUDE.md", b""),
        ("docs/AGENTS.md", b""),
        (".claude/skills/one.md", b""),
        ("data/report.xlsx", b""),
        ("reference/large.csv", b"0" * (LIMIT + 1)),
        ("docs/notes.md", b"C:" + b"\\Users\\someone\\Documents"),
        ("results/record.json", b"C:" + b"\\\\Users\\\\someone"),
        ("run.py", b"token = 'ghp_" + b"a" * 36 + b"'"),
        ("notes.txt", b"-----BEGIN " + b"RSA PRIVATE KEY-----"),
    ],
)
def test_private_files_are_refused(name, content):
    assert list(file_problems(name, content))


def test_ordinary_files_are_shared():
    assert not list(file_problems("docs/runbook.md", b"Open <Downloads> and run.py"))
