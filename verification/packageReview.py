"""Verify a saved revision package without executing any code from the ZIP."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from verification.packages.verifyRevisionTraces import MEMBERS, verify


def verify_package(path=Path("results/revisionTraces/Sampaguita-Phase-F.zip")):
    with TemporaryDirectory() as folder, ZipFile(path) as package:
        files = package.namelist()
        expected = MEMBERS | {"SHA256SUMS.txt"}
        if len(files) != len(expected) or set(files) != expected:
            raise ValueError("Unexpected, duplicate or missing file in the revision package")
        for name in files:
            Path(folder, name).write_bytes(package.read(name))
        verify(Path(folder))
