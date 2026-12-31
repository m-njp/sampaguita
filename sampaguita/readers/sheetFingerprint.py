"""A fingerprint of a worksheet's column layout, the same for every sheet made from one template."""

import json
from hashlib import sha256


def _digest(layout):
    return sha256(json.dumps(layout, separators=(",", ":")).encode()).hexdigest()


def worksheet_template_hash(sheet: dict) -> str:
    layout = []
    for row in sheet["rows"]:
        if len(row["cells"]) < 2:
            continue
        columns = tuple(sorted(cell["address"].rstrip("0123456789") for cell in row["cells"]))
        if columns not in layout:
            layout.append(columns)
            if len(layout) == 3:
                break
    return _digest(layout)
