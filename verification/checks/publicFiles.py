"""Refuse to share private files, large files, local paths or keys. Reads the files git tracks."""

import re
import subprocess
from pathlib import Path, PurePosixPath

LIMIT = 5_000_000
PRIVATE_NAMES = {"claude.md", "claude.local.md", "agents.md", "skill.md"}
PRIVATE_FOLDERS = {".claude", ".agents", ".venv", ".venv-neural", "cache", "private-records"}
PRIVATE_SUFFIXES = {".safetensors", ".npz", ".zip", ".xls", ".xlsx", ".pdf", ".pem", ".key"}
CONTENT = {
    "local user path": re.compile(rb"[A-Za-z]:(?:\\|/)+Users(?:\\|/)+\w|/(?:home|Users)/\w+/"),
    "private key": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY"),
    "access key": re.compile(
        rb"AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|hf_[A-Za-z0-9]{30,}"
        rb"|\bsk-[A-Za-z0-9_-]{24,}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}"
    ),
}


def file_problems(name, content):
    path = PurePosixPath(name)
    if path.name.lower() in PRIVATE_NAMES or path.name.startswith(".env"):
        yield f"{name}: private file"
    if PRIVATE_FOLDERS & set(path.parts):
        yield f"{name}: private folder"
    if path.suffix.lower() in PRIVATE_SUFFIXES:
        yield f"{name}: {path.suffix} files are not shared"
    if len(content) > LIMIT:
        yield f"{name}: larger than {LIMIT:,} bytes"
    for label, pattern in CONTENT.items():
        if pattern.search(content):
            yield f"{name}: contains a {label}"


def tracked_files():
    listed = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True).stdout
    return [name for name in listed.decode("utf8").split("\0") if name]


def staged_content(name):
    return subprocess.run(["git", "show", f":{name}"], check=True, capture_output=True).stdout


def check():
    names = tracked_files()
    changed = subprocess.run(["git", "diff", "--name-only", "-z"], check=True, capture_output=True).stdout
    changedNames = set(changed.decode("utf8").split("\0"))
    problems = []
    for name in names:
        content = staged_content(name) if name in changedNames or not Path(name).is_file() else Path(name).read_bytes()
        problems += file_problems(name, content)
    if problems:
        raise SystemExit("These files must not be shared:\n" + "\n".join(problems))
    print(f"{len(names)} shared files checked, no problems")
