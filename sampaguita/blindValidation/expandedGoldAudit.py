"""Blinded expanded-class gold for the Region I development panel (22 classes, both years)."""

import argparse
import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from sampaguita.core.movedPaths import current_path
from sampaguita.core.shared import display, sha
from sampaguita.model.faceStatementOntology import EXPANDED

PANEL = Path("results/regionOnePanel")
OUT = Path("results/dashboard/development")
PACKAGE = OUT / "auditPackage"
PREFIX = "qwen-expanded|"
PER_CLASS = 14
YEARS = (2024, 2023)
XLRD = Path("artifacts/regionOnePanel/xlrd-2.0.2.zip")
INSTRUCTIONS = Path("private-records/remediation-audit-instructions.md")
LABEL = "AI-reviewed, pending independent sign-off"


def load(jsonPath):
    return json.loads(Path(jsonPath).read_text(encoding="utf8"))


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, default=str, indent=1, allow_nan=False
    ).encode()


def put(path, data):
    path = Path(path)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Refusing to replace {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as outputStream:
        outputStream.write(data)


def rank(slot):
    return hashlib.sha256((PREFIX + slot).encode()).hexdigest()


def books():
    return [member for member in load(PANEL / "inventory.json") if "book" in member]


def draw(inventory, perClass=PER_CLASS):
    out = []
    for cls in EXPANDED:
        keys = [f"{member['id']}/{cls}/{year}" for member in inventory for year in YEARS]
        out += sorted(keys, key=rank)[:perClass]
    return sorted(out, key=rank)


def instructions():
    text = INSTRUCTIONS.read_text(encoding="utf8")
    head = (
        "# Blinded expanded-class gold: Region I development panel "
        f"({LABEL})\n\n"
        "This package is the development-panel counterpart of the locked fresh-panel audit. "
        "Only the `expanded` group is listed in `slots.json`; write `gold.json` with an "
        "`expanded` object only (no `highlights` or `pdf`). Every other rule below applies "
        "unchanged. You never see or infer any system's predictions. Work only inside this "
        "package folder.\n\n---\n\n"
    )
    old = "never open anything under\n  `Sampaguita-V2.5` or `Phase4-Fresh-Inputs`."
    new = (
        "never open anything else under\n  `Sampaguita-V2.5` (this package sits inside it, so "
        "stay inside this package folder) or `Phase4-Fresh-Inputs`."
    )
    if old not in text:
        raise ValueError("Locked audit instructions changed")
    return head + text.replace(old, new).split("\n", 2)[2]


def package():
    inventory = books()
    slots = draw(inventory)
    for member in inventory:
        sourcePath = PANEL / member["book"]
        if sha(sourcePath) != member["book_sha"]:
            raise ValueError(f"Source changed: {sourcePath}")
        target = PACKAGE / "sources" / Path(member["book"]).name
        put(target, sourcePath.read_bytes())
    put(PACKAGE / "tools" / XLRD.name, XLRD.read_bytes())
    municipalities = [
        dict(
            id=str(member["id"]),
            province=member["province"],
            municipality=member["town"],
            workbook=Path(member["book"]).name,
        )
        for member in inventory
    ]
    put(
        PACKAGE / "slots.json",
        canonical(
            dict(municipalities=municipalities, slots=dict(highlights=[], expanded=slots, pdf=[]))
        ),
    )
    put(PACKAGE / "AUDIT.md", instructions().encode())
    counts = Counter(slotKey.split("/")[1] for slotKey in slots)
    print(len(slots), "slots;", len(counts), "classes;", min(counts.values()), "per class minimum")
    return slots


def import_gold(path):
    from sampaguita.structure.cellReread import rawbook, reread

    slots = load(PACKAGE / "slots.json")["slots"]["expanded"]
    for sourcePath in (PACKAGE / "sources").iterdir():
        member = next(member for member in books() if Path(member["book"]).name == sourcePath.name)
        if sha(sourcePath) != member["book_sha"]:
            raise ValueError(f"Package source changed: {sourcePath}")
    submitted = Path(path).read_bytes()
    gold = json.loads(submitted).get("expanded") or {}
    missing = sorted(set(slots) - set(gold))
    extra = sorted(set(gold) - set(slots))
    if missing or extra:
        raise ValueError(f"Gold must list every slot once: {len(missing)} missing, {len(extra)} extra")
    byId = {str(member["id"]): member for member in books()}
    raws, results, verified = {}, {}, {}
    for slotKey in slots:
        goldAnswer = gold[slotKey]
        if not goldAnswer.get("available"):
            results[slotKey] = "unavailable: " + str(goldAnswer.get("reason", ""))
            continue
        member = byId[slotKey.split("/")[0]]
        if member["id"] not in raws:
            raws[member["id"]] = dict(rawbook(PANEL / member["book"]))
        cells = [goldAnswer["cell"]] + ([goldAnswer["alternate"]] if goldAnswer.get("alternate") else [])
        values = {cellAddress: reread(raws[member["id"]].get(goldAnswer["sheet"], {}).get(cellAddress)) for cellAddress in cells}
        valuesMatch = all(value is not None and display(value) == Decimal(str(goldAnswer["value"])) for value in values.values())
        results[slotKey] = "verified" if valuesMatch else "reread mismatch"
        if valuesMatch:
            record = dict(
                sheet=goldAnswer["sheet"],
                cell=goldAnswer["cell"],
                caption=goldAnswer.get("caption", ""),
                axis=goldAnswer.get("axis", ""),
                raw=str(values[goldAnswer["cell"]]),
                value=str(Decimal(str(goldAnswer["value"]))),
                unit=goldAnswer.get("unit", ""),
            )
            if goldAnswer.get("alternate"):
                record["alternate"] = goldAnswer["alternate"]
            verified[slotKey] = record
    put(OUT / "expanded_gold_submitted.json", submitted)
    put(OUT / "expanded_gold.json", canonical(verified))
    put(OUT / "expanded_reread.json", canonical(results))
    files = [
        "expanded_gold_submitted.json",
        "expanded_gold.json",
        "expanded_reread.json",
        "auditPackage/slots.json",
        "auditPackage/AUDIT.md",
    ]
    seal = {(OUT / fileName).as_posix(): sha(OUT / fileName) for fileName in files}
    seal["label"] = LABEL
    put(OUT / "seal_expanded_gold.json", canonical(seal))
    counts = Counter(result.split(":")[0] for result in results.values())
    print(json.dumps(dict(counts), indent=1))
    return verified, results


def check_seal():
    seal = load(OUT / "seal_expanded_gold.json")
    for sealedPath, sealedHash in seal.items():
        if sealedPath != "label":
            assert sha(current_path(sealedPath)) == sealedHash, sealedPath
    return seal


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--package", action="store_true")
    mode.add_argument("--import", dest="gold", type=Path)
    args = parser.parse_args(arguments)
    if args.package:
        package()
    else:
        import_gold(args.gold)
