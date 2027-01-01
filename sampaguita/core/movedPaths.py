import json
from functools import cache
from pathlib import Path

PATH_MAP = Path(__file__).resolve().parents[2] / "pathMap.json"


@cache
def recorded_moves():
    return json.loads(PATH_MAP.read_text(encoding="utf8"))["files"]


def current_path(recordedPath):
    recordedText = Path(recordedPath).as_posix()
    return Path(recorded_moves().get(recordedText, recordedText))
