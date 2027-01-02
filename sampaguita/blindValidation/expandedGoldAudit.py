"""Blinded expanded-class gold for the Region I development panel (22 classes, both years)."""

import argparse
import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from sampaguita.core.movedPaths import current_path
from sampaguita.core.policy import upper_bound
from sampaguita.core.shared import display, sha
from sampaguita.model.faceStatementOntology import EXPANDED
from sampaguita.structure.cellReread import XLRD

PANEL = Path("results/regionOnePanel")
OUT = Path("results/dashboard/development")
PACKAGE = OUT / "auditPackage"
PREFIX = "qwen-expanded|"
PER_CLASS = 14
YEARS = (2024, 2023)
INSTRUCTIONS = Path("private-records/remediation-audit-instructions.md")
LABEL = "AI-reviewed, pending independent sign-off"


def load(jsonPath):
    return json.loads(Path(jsonPath).read_text(encoding="utf8"))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, indent=1, allow_nan=False).encode()


def put(path, data):
    path = Path(path)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Refusing to replace {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def books():
    return [member for member in load(PANEL / "inventory.json") if "book" in member]


def draw(inventory):
    def rank(slot):
        return hashlib.sha256((PREFIX + slot).encode()).hexdigest()

    groups = [[f"{member['id']}/{cls}/{year}" for member in inventory for year in YEARS] for cls in EXPANDED]
    return sorted((slot for group in groups for slot in sorted(group, key=rank)[:PER_CLASS]), key=rank)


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
        source = PANEL / member["book"]
        if sha(source) != member["book_sha"]:
            raise ValueError(f"Source changed: {source}")
        put(PACKAGE / "sources" / source.name, source.read_bytes())
    put(PACKAGE / "tools" / XLRD.name, XLRD.read_bytes())
    towns = [
        dict(id=str(member["id"]), province=member["province"], municipality=member["town"], workbook=Path(member["book"]).name)
        for member in inventory
    ]
    put(PACKAGE / "slots.json", canonical(dict(municipalities=towns, slots=dict(highlights=[], expanded=slots, pdf=[]))))
    put(PACKAGE / "AUDIT.md", instructions().encode())
    counts = Counter(slot.split("/")[1] for slot in slots)
    print(len(slots), "slots;", len(counts), "classes;", min(counts.values()), "per class minimum")
    return slots


def verdict_of(prediction, gold):
    if not prediction.get("cell"):
        return "silent (abstained, value available)" if gold else "correct abstention"
    if not gold:
        return "wrong (value where gold says not printed)"
    return "correct" if Decimal(prediction["value"]) == Decimal(gold["value"]) else "wrong peso"


def score_expanded(wide, gold, slots):
    rows = {}
    for slot in slots:
        prediction, answer = wide.get(slot, {}), gold.get(slot)
        rows[slot] = dict(
            verdict=verdict_of(prediction, answer),
            filled=bool(prediction.get("cell")),
            tier=prediction.get("tier"),
            evidence=prediction.get("evidence"),
            cell_match=bool(prediction.get("cell") and answer and prediction["cell"] in (answer["cell"], answer.get("alternate"))),
        )
    counts = Counter(row["verdict"] for row in rows.values())
    filled, wrong = sum(row["filled"] for row in rows.values()), sum(count for verdict, count in counts.items() if verdict.startswith("wrong"))
    return dict(
        counts=dict(sorted(counts.items())),
        filled=filled,
        wrong=wrong,
        audited=len(slots),
        wrong_rate_of_filled=round(wrong / max(1, filled), 6),
        wrong_upper=round(upper_bound(wrong, filled), 6),
        rows=rows,
    )


def verify_answer(raw, answer):
    from sampaguita.structure.cellReread import reread

    cells = [answer[name] for name in ("cell", "alternate") if answer.get(name)]
    values = [reread(raw.get(answer["sheet"], {}).get(cell)) for cell in cells]
    amount = Decimal(str(answer["value"]))
    if any(value is None or display(value) != amount for value in values):
        return None
    record = {name: answer.get(name, "") for name in ("sheet", "cell", "caption", "axis", "unit")} | dict(raw=str(values[0]), value=str(amount))
    return record | (dict(alternate=answer["alternate"]) if answer.get("alternate") else {})


def verify_answers(gold, folder, memberById):
    from sampaguita.structure.cellReread import rawbook

    raws, results, verified = {}, {}, {}
    for slot, answer in gold.items():
        if not answer.get("available"):
            results[slot] = "unavailable: " + str(answer.get("reason", ""))
            continue
        ident = slot.split("/")[0]
        if ident not in raws:
            raws[ident] = dict(rawbook(folder / memberById[ident]["book"]))
        record = verify_answer(raws[ident], answer)
        results[slot] = "verified" if record else "reread mismatch"
        verified |= {slot: record} if record else {}
    return results, verified


def import_gold(path):
    slots = load(PACKAGE / "slots.json")["slots"]["expanded"]
    recorded = {Path(member["book"]).name: member["book_sha"] for member in books()}
    for source in (PACKAGE / "sources").iterdir():
        if sha(source) != recorded[source.name]:
            raise ValueError(f"Package source changed: {source}")
    submitted = Path(path).read_bytes()
    gold = json.loads(submitted).get("expanded") or {}
    missing, extra = set(slots) - set(gold), set(gold) - set(slots)
    if missing or extra:
        raise ValueError(f"Gold must list every slot once: {len(missing)} missing, {len(extra)} extra")
    results, verified = verify_answers({slot: gold[slot] for slot in slots}, PANEL, {str(member["id"]): member for member in books()})
    put(OUT / "expanded_gold_submitted.json", submitted)
    put(OUT / "expanded_gold.json", canonical(verified))
    put(OUT / "expanded_reread.json", canonical(results))
    names = ("expanded_gold_submitted.json", "expanded_gold.json", "expanded_reread.json", "auditPackage/slots.json", "auditPackage/AUDIT.md")
    put(OUT / "seal_expanded_gold.json", canonical({(OUT / name).as_posix(): sha(OUT / name) for name in names} | dict(label=LABEL)))
    print(json.dumps(Counter(result.split(":")[0] for result in results.values()), indent=1))


def check_seal():
    seal = load(OUT / "seal_expanded_gold.json")
    for path, recorded in seal.items():
        if path != "label":
            assert sha(current_path(path)) == recorded, path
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
