"""The ZIP attached to a release: what was trained, and the calibration that tells it when to stay silent.

The ZIP is not written when any file is missing: without calibration a downloaded model can only guess.
"""

import hashlib
import zipfile
from pathlib import Path, PurePosixPath

from sampaguita.model.statementWording import SPLITS
from verification.checks.publicFiles import CONTENT

TRAINED = ("adapter_config.json", "adapter_model.safetensors", "ood.safetensors", "section_head.safetensors", "vocab.json")
PAPERS = ("LICENSE", "NOTICE")
DATE = (2027, 1, 1, 0, 0, 0)


def release_files(folder):
    """Name in the ZIP and file on disk."""
    names = [f"fold{fold}/{name}" for fold in range(SPLITS) for name in TRAINED]
    names += [f"{kind}{fold}.npz" for kind in ("oof", "oof_sec") for fold in range(SPLITS)] + ["rows.jsonl"]
    files = {(PurePosixPath(folder.as_posix()) / name).as_posix(): folder / name for name in names}
    return files | {(PurePosixPath(folder.as_posix()) / name).as_posix(): Path(name) for name in PAPERS}


def pack(folder, out):
    """Write the ZIP and return the record that reference/trainedFiles.json needs once it is published."""
    files = release_files(folder)
    missing = [name for name, path in files.items() if not path.is_file()]
    if missing:
        raise SystemExit("These files are missing, so nothing was packed:\n" + "\n".join(missing))
    contents = {name: path.read_bytes() for name, path in files.items()}
    for name, content in contents.items():
        if name.endswith((".json", ".jsonl")) and any(pattern.search(content) for pattern in CONTENT.values()):
            raise SystemExit(f"{name} holds a local path or a key, so it must not be published")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in contents.items():
            member = zipfile.ZipInfo(name, DATE)
            member.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(member, content)
    return dict(sha256=hashlib.sha256(out.read_bytes()).hexdigest(), bytes=out.stat().st_size, folder=folder.as_posix(), files=len(files))
