"""Check all decoded sources before comparing workbooks and PDFs."""

from pathlib import Path

from sampaguita.core.shared import ARCHIVE, CACHE, read, sha

FILES = (CACHE / "sheets.jsonl", CACHE / "pages.jsonl")
MANIFEST = ARCHIVE / "cache.csv"


def verify_cache():
    records = read(MANIFEST)
    if len(records) != len(FILES) or {row["path"] for row in records} != {filePath.as_posix() for filePath in FILES}:
        raise ValueError("Expected one checksum per sheet and page cache. Run Run.cmd --fresh.")
    for row in records:
        path = Path(row["path"])
        if sha(path) != row["sha256"]:
            raise ValueError(f"Cache checksum mismatch for {path}. Run Run.cmd --fresh.")
