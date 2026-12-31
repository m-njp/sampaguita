"""Resolve paths written in sealed records to where those files live now, from pathMap.json at the project root."""

import json
from functools import cache
from pathlib import Path

PATH_MAP = Path(__file__).resolve().parents[2] / "pathMap.json"


@cache
def recorded_moves():
    return json.loads(PATH_MAP.read_text(encoding="utf8"))["files"]


def current_path(recordedPath):
    """Where a project-relative path written in a seal or manifest lives today."""
    recordedText = Path(recordedPath).as_posix()
    return Path(recorded_moves().get(recordedText, recordedText))
