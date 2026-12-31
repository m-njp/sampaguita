"""Replay the distributed evidence packages with isolated standard Python."""

import hashlib
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

PACKAGES = [
    ("extractionArchive/Sampaguita-Phase-A.zip", "verify.py"),
    ("extractionArchive/Sampaguita-Phase-B.zip", "verify_b.py"),
    ("extractionArchive/Sampaguita-Phase-C.zip", "verify_c.py"),
    ("publishedSummaries/Sampaguita-PDF-Review.zip", "followup.py"),
    ("revisionTraces/Sampaguita-Phase-F.zip", "verify_f.py"),
]

# Each shipped script, pinned to the reviewed source it was packaged from. The naming cleanup renamed
# those sources (successor shown), so the sealed copies are checked by hash rather than against live files.
PACKAGED_SOURCES = {
    ("extractionArchive/Sampaguita-Phase-A.zip", "verify.py"): ("verification/packages/verifyExtraction.py", "a6729d94ac246418c39dbb988ff675dd8c476b2f0019af68a5dd7378996c3900"),
    ("extractionArchive/Sampaguita-Phase-B.zip", "verify_b.py"): ("verification/packages/verifyFormulaEvidence.py", "9ab7c130a9d9ae7f00569e39efe5c8971eb9461dc1d3a0108a4afdef5e405341"),
    ("extractionArchive/Sampaguita-Phase-C.zip", "verify_c.py"): ("verification/packages/verifyEntryLedger.py", "5d628b9b767dbe5c103f6a392b61355426b2de4714d6cf662be4155da067c7b1"),
    ("extractionArchive/Sampaguita-Phase-C.zip", "entry_checks.py"): ("verification/checks/entryChecks.py", "7b00ce50fc6dfc5db6c35cccbd92c90c544e9d071ef21153d3163d30dc2e20bc"),
    ("publishedSummaries/Sampaguita-PDF-Review.zip", "followup.py"): ("sampaguita/pdfReview/fiscalYearFollowup.py", "ea82775b89c6b4887c077838f72b5f3d5c0f99d5133f8b9cb6978aec9ae2a94f"),
    ("publishedSummaries/Sampaguita-PDF-Review.zip", "verify_d.py"): ("verification/packages/verifyPublishedSummaries.py", "2dd1147696809f187c63f3bc6834192746002255c1dfb98596cb79a49c083d9f"),
    ("revisionTraces/Sampaguita-Phase-F.zip", "verify_f.py"): ("verification/packages/verifyRevisionTraces.py", "80f62c7d70bfc3c412a89b2000afca0c921914b271619097ddb27345b79baf47"),
    ("revisionTraces/Sampaguita-Phase-F.zip", "trace_revisions.py"): ("sampaguita/pdfReview/revisionTraces.py", "534c00b6e322d716d1a72723675b781a3e83a37cda3b61f065925bf87117865c"),
    ("revisionTraces/Sampaguita-Phase-F.zip", "narratives.py"): ("sampaguita/pdfReview/narrativeSearch.py", "f9c93473368ebe0a43ef1beaa30d730137616b208efa04f8ba40975df7b51881"),
}

REPLAY = """
import importlib.util, runpy, sys
sys.path.append('.')
assert importlib.util.find_spec('torch') is None
runpy.run_path(sys.argv[1], run_name='__main__')
assert 'torch' not in sys.modules
"""


@pytest.mark.parametrize(("package", "script"), PACKAGES)
def test_portable_verifier_without_site_packages(package, script, tmp_path):
    with ZipFile(Path("results") / package) as archive:
        for name in archive.namelist():
            assert Path(name).name == name and ":" not in name
            data = archive.read(name)
            if name.endswith(".py"):
                successor, recordedHash = PACKAGED_SOURCES[package, name]
                assert Path(successor).is_file()
                assert hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest() == recordedHash
            with (tmp_path / name).open("xb") as stream:
                stream.write(data)
    subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", REPLAY, script],
        cwd=tmp_path,
        check=True,
    )
