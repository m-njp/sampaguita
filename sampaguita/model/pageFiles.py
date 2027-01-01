import json
from pathlib import Path

PAGES = Path("artifacts/model/statementReader/pages.jsonl")


def read_pages(path=PAGES):
    with open(path, encoding="utf8") as stream:
        return [json.loads(line) for line in stream]
