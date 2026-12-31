"""Sampaguita 2.5P pre-blind freeze: every file that can change a prediction or a score, hashed once."""

import hashlib
import json
import platform
from datetime import date
from pathlib import Path

FREEZE = Path("artifacts/freezeManifest.json")
DIGEST = FREEZE.with_suffix(".sha256")
WEIGHTS = Path("artifacts/qwen3-0.6b")
# The last freeze, deleted with its predecessors at the owner's request on 2026-12-31; the next one names it.
DELETED_FREEZE = "ceef8131ace7db5010d85b8b4bed6144781b925d8351b16e8dc55be979857f80"
FILES = (
    "run.py",
    "pathMap.json",
    "Run.cmd",
    "pyproject.toml",
    "requirements.txt",
    "verification/tests/testModel.py",
    "verification/checks/diskUsage.py",
    "docs/blind-validation-protocol.md",
    "docs/blind-audit-instructions.md",
    "docs/remediation-blind-protocol.md",
    "sampaguita/discovery/unknownCaptions.py",
    "sampaguita/reports/builders/studyPages.py",
    f"{WEIGHTS}/source.json",
)
TREES = (
    "sampaguita/model",
    "sampaguita/structure",
    "sampaguita/accounting",
    "sampaguita/blindValidation",
    "sampaguita/commands",
    "sampaguita/core",
    "sampaguita/readers",
    "sampaguita/pdfReview",
    "artifacts/model",
    "artifacts/vendor",
    "results/dashboard/development",
)
SKIP = ("artifacts/model/explainer/cache/", "artifacts/model/blind/")


def sha(path):
    hasher = hashlib.sha256()
    with open(path, "rb") as fileStream:
        for chunk in iter(lambda: fileStream.read(1 << 20), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def frozen_files():
    files = [fileName for fileName in FILES if Path(fileName).is_file()]
    for tree in TREES:
        for path in sorted(Path(tree).rglob("*")):
            name = path.as_posix()
            if (
                path.is_file()
                and path.suffix != ".pyc"
                and "__pycache__" not in path.parts
                and not any(skipped in name for skipped in SKIP)
            ):
                files.append(name)
    return sorted(set(files))


def weights():
    source = json.loads((WEIGHTS / "source.json").read_text(encoding="utf8"))
    for name, fileRecord in source["files"].items():
        got = sha(WEIGHTS / name)
        assert got == (fileRecord if isinstance(fileRecord, str) else fileRecord["sha256"]), name
    return dict(repo=source.get("repo"), revision=source["revision"], files=len(source["files"]))


def write():
    import numpy

    manifest = dict(
        created=date.today().isoformat(),
        purpose="Sampaguita 2.5P pre-blind freeze, written before any fresh blind file is opened",
        primary_arm="v25p",
        model_tag="multitaskRecipe",
        files={frozenFile: sha(frozenFile) for frozenFile in frozen_files()},
        weights=weights(),
        supersedes=dict(
            freeze=dict(digest=DELETED_FREEZE, state="deleted on 2026-12-31 at the owner's request"),
        ),
        environment=dict(python=platform.python_version(), numpy=numpy.__version__),
    )
    data = json.dumps(manifest, indent=1, sort_keys=True).encode()
    if FREEZE.exists() and FREEZE.read_bytes() != data:
        raise SystemExit("Refusing to replace the 2.5P freeze manifest")
    FREEZE.write_bytes(data)
    text = sha(FREEZE) + "  " + FREEZE.name + "\n"
    if DIGEST.exists() and DIGEST.read_text(encoding="utf8") != text:
        raise SystemExit("Refusing to replace the 2.5P freeze digest")
    if not DIGEST.exists():
        with DIGEST.open("x", encoding="utf8", newline="\n") as digestStream:
            digestStream.write(text)
    return manifest


def verify(full=True):
    if not FREEZE.exists():
        raise SystemExit("No pre-blind freeze exists. Write one with: run.py freeze write")
    recorded = DIGEST.read_text(encoding="utf8").split()[0]
    assert sha(FREEZE) == recorded, "freeze manifest changed"
    manifest = json.loads(FREEZE.read_text(encoding="utf8"))
    changed = [
        fileName
        for fileName, fileHash in manifest["files"].items()
        if not Path(fileName).is_file() or sha(fileName) != fileHash
    ]
    assert not changed, ("frozen files changed", changed[:10])
    now = frozen_files()
    assert now == sorted(manifest["files"]), (
        "frozen file set changed",
        sorted(set(now) ^ set(manifest["files"]))[:10],
    )
    if full:
        assert weights()["revision"] == manifest["weights"]["revision"]
    return dict(
        digest=recorded,
        files=len(manifest["files"]),
        weights=manifest["weights"]["revision"],
    )
