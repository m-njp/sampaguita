import pytest

from sampaguita.core.shared import write_csv
from verification.checks.sourceCache import verify_cache


@pytest.mark.parametrize("repeat", [0, 1, 2])
def test_missing_cache_record(tmp_path, monkeypatch, repeat):
    monkeypatch.chdir(tmp_path)
    manifest = tmp_path / "cache.csv"
    monkeypatch.setattr("verification.checks.sourceCache.MANIFEST", manifest)
    write_csv(manifest, [{"path": "cache/pages.jsonl", "sha256": "bad"}] * repeat, ["path", "sha256"])
    with pytest.raises(ValueError, match="Expected one checksum"):
        verify_cache()
