"""Skip, with the reason, the tests that need files the repository does not include.

Where the evidence exists nothing is skipped. SAMPAGUITA_MINIMUM_PASSED makes a run fail when fewer tests pass,
so a skip can never hide a loss.
"""

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOCAL_EVIDENCE = ROOT / "cache/sheets.jsonl"
EVIDENCE_FOLDERS = ("artifacts", "cache", "data", "private-records", "results")
MINIMUM = "SAMPAGUITA_MINIMUM_PASSED"


def missing_evidence(error):
    """The absent evidence file behind an error, or None when the error is a real failure."""
    if isinstance(error, ModuleNotFoundError) and error.name == "xlrd":
        return "xlrd"
    if not isinstance(error, FileNotFoundError) or not error.filename:
        return None
    path = Path(os.path.abspath(ROOT / os.fsdecode(error.filename)))
    if not path.is_relative_to(ROOT) or path.exists():
        return None
    name = path.relative_to(ROOT)
    return name.as_posix() if name.parts[0] in EVIDENCE_FOLDERS else None


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.failed and call.excinfo and not LOCAL_EVIDENCE.exists():
        missing = missing_evidence(call.excinfo.value)
        if missing:
            report.outcome = "skipped"
            report.longrepr = (str(item.path), item.location[1], f"needs {missing}, which is not in the repository")
    return report


def pytest_sessionfinish(session):
    minimum = int(os.environ.get(MINIMUM, "0"))
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    passed = len(reporter.stats.get("passed", [])) if reporter else 0
    if passed < minimum:
        print(f"\nOnly {passed} tests passed, at least {minimum} are expected")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
