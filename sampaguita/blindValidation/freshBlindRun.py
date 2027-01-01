"""Fresh blind validation of Sampaguita 2.5P: ingest, lock, frozen runs, seals and scores."""

import hashlib
import json
import math
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile, is_zipfile

from sampaguita.core.shared import sha

PATHS = dict(blind=Path("results/dashboard/blind"), work=Path("artifacts/model/blind"))
PROTOCOL = Path("private-records/blind-validation-protocol.md")
EXTRA = dict(blind=Path("results/dashboard/blind/extra"), work=Path("artifacts/model/blind/extra"))
MANIFEST = "manifest.csv"
KINDS = ("summary", "archive", "workbook")
PREFIX = "sampaguita-phase4-fresh-v1"
YEAR = 2024
PER_PROVINCE, EXAMINE, MINIMUM, TARGET = 10, 20, 5, 50
DRAWS, BOOT, SEED = 300, 10_000, 20261216
SPREADSHEET = (".xls", ".xlsx", ".xlsm")
LINES = ("assets", "liabilities", "equity", "revenue", "expenses")
ROWS = re.compile(r"[A-Z]+")


def use_extra():
    PATHS.update(EXTRA)


def extra():
    return PATHS["blind"] == EXTRA["blind"]


def blind():
    return PATHS["blind"]


def work():
    return PATHS["work"]


def load(jsonPath):
    return json.loads(Path(jsonPath).read_text(encoding="utf8"))


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, default=str, indent=1, allow_nan=False
    ).encode()


def write(path, value):
    put(path, canonical(value))


def put(path, data):
    path = Path(path)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Refusing to replace {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as outputStream:
        outputStream.write(data)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def province_key(name):
    return digest(f"{PREFIX}|province|{name.strip()}")


def town_key(province, name):
    return digest(f"{PREFIX}|municipality|{province.strip()}|{name.strip()}")


def member(names):
    books = [
        memberName
        for memberName in names
        if Path(memberName).suffix.lower() in SPREADSHEET and re.search("fs|financial", Path(memberName).stem, re.I)
    ]
    if len(books) == 1:
        return books[0], "workbook"
    if len(books) > 1:
        financialStatementBooks = [bookName for bookName in books if "fs" in Path(bookName).stem.lower()]
        return (financialStatementBooks[0], "workbook") if len(financialStatementBooks) == 1 else (None, "multiple workbooks")
    return None, "no workbook"


KEYS = dict(
    municipality=("municipality", "municipality_name", "lgu", "lgu_name", "town"),
    province=("province", "province_name"),
    region=("region", "region_name"),
    kind=("kind", "type", "document_kind", "doc_kind", "category", "class"),
    title=("title", "document_title", "doc_title"),
    url=("url", "download_url", "href", "link"),
    file=("file", "file_name", "filename", "local_file", "saved_as", "path", "name"),
    sha256=("sha256", "sha", "hash"),
    status=("status", "result", "state"),
    doc=("doc_id", "document_id", "docid", "id", "doc"),
)


def field(document, name):
    low = {fieldName.lower(): fieldValue for fieldName, fieldValue in document.items()}
    return next((low[alias] for alias in KEYS[name] if alias in low and low[alias] not in (None, "")), None)


def flatten(value, context=None, key=None):
    context = dict(context or {})
    if isinstance(value, dict):
        scalars = {fieldName: fieldValue for fieldName, fieldValue in value.items() if not isinstance(fieldValue, (dict, list))}
        for name in ("province", "region"):
            if (fieldValue := field(scalars, name)) is not None:
                context[name] = fieldValue
        if field(scalars, "municipality"):
            record = context | {fieldName.lower(): fieldValue for fieldName, fieldValue in scalars.items()}
            if key is not None and field(scalars, "doc") is None:
                record["doc_id"] = key
            yield record
            context["municipality"] = field(scalars, "municipality")
        for fieldName, fieldValue in value.items():
            if isinstance(fieldValue, (dict, list)):
                yield from flatten(fieldValue, context, fieldName)
    elif isinstance(value, list):
        for fieldValue in value:
            yield from flatten(fieldValue, context)


def documents(meta):
    out = []
    for document in flatten(meta):
        record = {keyName: field(document, keyName) for keyName in KEYS}
        if record["municipality"] and record["province"] and (record["file"] or record["url"]):
            record["doc"] = str(record["doc"] or record["url"] or record["file"])
            out.append(record)
    if not out:
        raise ValueError("No document records with municipality, province and file were found")
    return out


def listing(meta):
    out = defaultdict(set)
    region = {}
    for document in flatten(meta):
        province, town = field(document, "province"), field(document, "municipality")
        if province and town:
            out[str(province).strip()].add(str(town).strip())
            region[str(province).strip()] = field(document, "region")
    return {province: sorted(towns) for province, towns in out.items()}, region


def kind_of(document):
    text = " ".join(str(document.get(field) or "") for field in ("kind", "title", "file", "url")).lower()
    if "summary" in text:
        return "summary"
    if Path(str(document.get("file") or "")).suffix.lower() == ".zip" or re.search(
        r"\baar\b|audit report|part", text
    ):
        return "archive"
    return "other"


def located(inputs, document):
    name = Path(str(document.get("file") or "")).name
    for candidatePath in (inputs / "files" / name, inputs / name):
        if name and candidatePath.is_file():
            fileHash = sha(candidatePath)
            return candidatePath, fileHash, (not document.get("sha256") or str(document["sha256"]).lower() == fileHash)
    return None, None, False


def classify(inputs, docs):
    found = dict(pdfs=[], archives=[], bad=[], books=[])
    for document in docs:
        path, documentHash, isLocated = located(inputs, document)
        kind = document["kind"] if document.get("kind") in KINDS else kind_of(document)
        if kind not in KINDS:
            continue
        if not path or not isLocated:
            found["bad"].append(
                dict(doc=document["doc"], kind=kind, reason="missing" if not path else "hash mismatch")
            )
            continue
        head = path.read_bytes()[:4]
        if kind == "summary" and head == b"%PDF":
            found["pdfs"].append(dict(doc=document["doc"], path=path, sha256=documentHash))
        elif kind == "archive" and is_zipfile(path):
            with ZipFile(path) as zipArchive:
                found["archives"].append(dict(doc=document["doc"], path=path, sha256=documentHash, names=zipArchive.namelist()))
        elif (
            kind == "workbook"
            and path.suffix.lower() in SPREADSHEET
            and (head[:2] == b"PK" or head == bytes.fromhex("D0CF11E0"))
        ):
            found["books"].append(dict(doc=document["doc"], path=path, sha256=documentHash, names=[path.name]))
        else:
            found["bad"].append(dict(doc=document["doc"], kind=kind, reason="not a valid " + kind))
    archivesOk = bool(found["archives"] or found["books"]) and not [
        badDocument for badDocument in found["bad"] if badDocument["kind"] in ("archive", "workbook")
    ]
    names = [(container, memberName) for container in found["archives"] + found["books"] for memberName in container["names"]]
    chosen, why = member([memberName for _, memberName in names])
    pdf = min(found["pdfs"], key=lambda pdfDocument: pdfDocument["sha256"]) if found["pdfs"] else None
    if chosen and pdf:
        cls = "complete pair"
    elif chosen:
        cls = "workbook only"
    elif why == "multiple workbooks":
        cls = "multiple workbooks"
    elif archivesOk and pdf:
        cls = "no workbook"
    else:
        cls = "unavailable"
    source = next((container for container, memberName in names if memberName == chosen), None)
    if source and source in found["books"]:
        source = dict(source, direct=True)
    return dict(
        cls=cls,
        member=chosen,
        archive=source,
        pdf=pdf,
        bad=found["bad"],
        archives=[dict(doc=archive["doc"], sha256=archive["sha256"], members=archive["names"]) for archive in found["archives"]],
    )


def manifest(source):
    import csv

    docs = defaultdict(list)
    with open(Path(source) / MANIFEST, encoding="utf-8-sig", newline="") as manifestStream:
        for rowPosition, row in enumerate(csv.DictReader(manifestStream)):
            row = {column.strip().lower(): (value or "").strip() for column, value in row.items() if column}
            if not (row.get("province") and row.get("municipality") and row.get("file")):
                raise ValueError(f"{MANIFEST} row {rowPosition + 2}: province, municipality and file are required")
            if row.get("kind") and row["kind"].lower() not in KINDS:
                raise ValueError(f"{MANIFEST} row {rowPosition + 2}: kind must be one of {KINDS}")
            docs[row["province"], row["municipality"]].append(
                dict(
                    doc=f"extra-{rowPosition + 1}",
                    file=row["file"],
                    kind=row.get("kind", "").lower() or None,
                    sha256=row.get("sha256") or None,
                    title=row["file"],
                )
            )
    return docs


def walk(provinces, classes):
    order, total, contributing = [], 0, []
    for province in sorted(provinces, key=province_key):
        if total >= TARGET:
            break
        capacity = min(PER_PROVINCE, TARGET - total)
        pairs = []
        for town in sorted(provinces[province], key=lambda town: town_key(province, town))[:EXAMINE]:
            if len(pairs) >= capacity:
                break
            classification = classes.get((province, town), dict(cls="unavailable", reason="not downloaded"))
            order.append(dict(province=province, municipality=town, rank=len(order) + 1, cls=classification["cls"]))
            if classification["cls"] == "complete pair":
                pairs.append(town)
        counted = len(pairs) >= min(MINIMUM, capacity)
        for entry in order:
            if entry["province"] == province:
                entry["province_status"] = "contributing" if counted else "insufficient"
        if counted:
            contributing.append(province)
            total += len(pairs)
    return order, contributing, total


def ingest(
    inputs,
    developmentHashes,
    cagayanHashes,
    developmentNames,
    cagayanNames,
    templates,
    metadata=None,
):
    from sampaguita.readers.sheetFingerprint import worksheet_template_hash
    from sampaguita.structure.cellReread import read_book

    inputs = Path(inputs)
    source = Path(metadata or inputs)
    if extra():
        docs = manifest(source)
        regions = {}
        classes = {documentKey: classify(inputs, documentGroup) for documentKey, documentGroup in docs.items()}
        keys = sorted(docs, key=lambda documentKey: town_key(*documentKey))
        order = [
            dict(
                province=province, municipality=town, rank=position + 1, cls=classes[province, town]["cls"], province_status="extra"
            )
            for position, (province, town) in enumerate(keys)
        ]
        contributing = sorted({province for province, _ in keys})
        total = sum(entry["cls"] == "complete pair" for entry in order)
    else:
        meta = {fileName: load(source / fileName) for fileName in ("listing.json", "downloads.json")}
        provinces, regions = listing(meta["listing.json"])
        docs = defaultdict(list)
        for document in documents(meta["downloads.json"]):
            docs[str(document["province"]).strip(), str(document["municipality"]).strip()].append(document)
        classes = {documentKey: classify(inputs, documentGroup) for documentKey, documentGroup in docs.items()}
        order, contributing, total = walk(provinces, classes)
    inventory, hashes = [], defaultdict(list)
    for entry in order:
        province, town = entry["province"], entry["municipality"]
        classification = classes.get((province, town), {})
        member = dict(
            id=town_key(province, town)[:12],
            province=province,
            town=town,
            region=regions.get(province),
            rank=entry["rank"],
            cls=entry["cls"],
            province_status=entry["province_status"],
            docs=sorted(document["doc"] for document in docs.get((province, town), [])),
            problems=classification.get("bad", []),
            archives=classification.get("archives", []),
        )
        member["stratum"] = (
            "panel"
            if entry["cls"] == "complete pair" and entry["province_status"] in ("contributing", "extra")
            else "insufficient province"
            if entry["cls"] == "complete pair"
            else entry["cls"]
        )
        if classification.get("member"):
            if classification["archive"].get("direct"):
                data = Path(classification["archive"]["path"]).read_bytes()
            else:
                with ZipFile(classification["archive"]["path"]) as zipArchive:
                    data = zipArchive.read(classification["member"])
            extension = (
                "xlsx" if data[:2] == b"PK" else "xls" if data[:4] == bytes.fromhex("D0CF11E0") else None
            )
            if extension:
                member["member"] = classification["member"]
                member["book"] = f"sources/{member['id']}.{extension}"
                put(blind() / member["book"], data)
                member["book_sha"] = sha(blind() / member["book"])
                hashes[member["book_sha"]].append(member["id"])
                sheets, _ = read_book(blind() / member["book"])
                member["templates"] = sorted(
                    {worksheet_template_hash(sheet) for sheet in sheets if sheet["state"] == "visible"}
                )
                member["template_seen"] = bool(
                    set(member["templates"]) & (templates["development"] | templates["cagayan"])
                )
            else:
                member["problems"].append(dict(kind="archive", reason="workbook member is not XLS or XLSX"))
                member["stratum"] = member["cls"] = "unreadable workbook"
        if classification.get("pdf"):
            member["summary"] = f"sources/{member['id']}.pdf"
            put(blind() / member["summary"], Path(classification["pdf"]["path"]).read_bytes())
            member["summary_sha"] = sha(blind() / member["summary"])
            hashes[member["summary_sha"]].append(member["id"])
        inventory.append(member)
    checks = dict(
        duplicate_sources={sourceHash: ids for sourceHash, ids in hashes.items() if len(ids) > 1},
        development_hash_overlap=sorted(sourceHash for sourceHash in hashes if sourceHash in developmentHashes),
        cagayan_hash_overlap=sorted(sourceHash for sourceHash in hashes if sourceHash in cagayanHashes),
        name_collisions=dict(
            development=sorted({member["town"] for member in inventory} & developmentNames),
            cagayan=sorted({member["town"] for member in inventory} & cagayanNames),
        ),
        template_overlap=dict(
            books=sum(bool(member.get("templates")) for member in inventory),
            with_development_template=sum(
                bool(set(member.get("templates", [])) & templates["development"]) for member in inventory
            ),
            with_cagayan_template=sum(
                bool(set(member.get("templates", [])) & templates["cagayan"]) for member in inventory
            ),
        ),
        contributing=contributing,
        panel_pairs=total,
        strata=dict(Counter(member["stratum"] for member in inventory)),
        provinces={
            province: dict(Counter(member["stratum"] for member in inventory if member["province"] == province)) for province in contributing
        },
    )
    for sourceHash, ids in checks["duplicate_sources"].items():
        for member in inventory:
            if member["id"] in ids and member["stratum"] == "panel":
                member["stratum"] = "excluded duplicate source"
    for member in inventory:
        if member.get("book_sha") in checks["development_hash_overlap"] + checks["cagayan_hash_overlap"]:
            member["stratum"] = "excluded known source"
    if extra():
        main = EXTRA["blind"].parent / "inventory.json"
        known = {
            member.get(field) for member in (load(main) if main.exists() else []) for field in ("book_sha", "summary_sha")
        }
        checks["main_panel_overlap"] = sorted(
            member["id"] for member in inventory if member.get("book_sha") in known - {None}
        )
        checks["panel"] = "extra (secondary, never gated)"
    write(blind() / "inventory.json", inventory)
    write(blind() / "ingest_checks.json", checks)
    files = [PROTOCOL, blind() / "inventory.json", blind() / "ingest_checks.json"]
    files += [blind() / member[field] for member in inventory for field in ("book", "summary") if field in member]
    lock = {path.as_posix(): sha(path) for path in files}
    lock |= {f"inputs/{path.name}": sha(path) for path in sorted(path for path in inputs.glob("*") if path.is_file())}
    if source != inputs and not extra():
        lock |= {
            f"metadata/{path.name}": sha(path) for path in sorted(path for path in source.glob("*") if path.is_file())
        }
    write(blind() / "lock.json", lock)
    return inventory, checks


def check_lock(inputs=None):
    for name, lockedHash in load(blind() / "lock.json").items():
        if name.startswith(("inputs/", "metadata/")):
            if inputs is not None and name.startswith("inputs/"):
                assert sha(Path(inputs) / name.split("/", 1)[1]) == lockedHash, name
            continue
        assert sha(name) == lockedHash, name


def seal(name, files):
    write(blind() / f"{name}.json", {Path(filePath).as_posix(): sha(filePath) for filePath in files})


def check_seal(name):
    for sealedPath, sealedHash in load(blind() / f"{name}.json").items():
        assert sha(sealedPath) == sealedHash, sealedPath


def panel(inventory, strata=("panel",)):
    return [member for member in inventory if member["stratum"] in strata]


def pdf_pairs(docs):
    from sampaguita.core.shared import read, write_csv
    from sampaguita.readers import pageText, tableLayout

    work().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work()) as temporaryFolder:
        temporaryPath = Path(temporaryFolder)
        (temporaryPath / "finances").mkdir()
        write_csv(temporaryPath / "finances/documents.csv", docs)
        old = pageText.DATA
        try:
            pageText.DATA = temporaryPath
            pageText.build(temporaryPath)
        finally:
            pageText.DATA = old
        tableLayout.run(temporaryPath, temporaryPath)
        return read(temporaryPath / "pairs.csv") if (temporaryPath / "pairs.csv").exists() else []


def pdf_value(pdfPair, year):
    if (
        not pdfPair
        or pdfPair["unit"] != "PHP assumed"
        or pdfPair["extraction"] != "pair"
        or pdfPair["printed"] not in ("left", "right")
    ):
        return None
    left = (year == YEAR) == (pdfPair["printed"] == "left")
    return pdfPair["left" if left else "right"]


def run_first_pass():
    from sampaguita.accounting.workbookPipeline import baseline, missing
    from sampaguita.structure.cellReread import read_book

    check_lock()
    inventory = load(blind() / "inventory.json")
    base, docs = {}, []
    for member in inventory:
        if member.get("book"):
            sheets, raw = read_book(blind() / member["book"])
            base.update(baseline(member, sheets, raw, YEAR))
        else:
            base.update(missing(member, YEAR))
        if member.get("summary"):
            docs.append(
                dict(
                    town=member["id"],
                    fiscal_year=YEAR,
                    file=str((blind() / member["summary"]).resolve()),
                    sha256=member["summary_sha"],
                )
            )
    pdf = [pdfPair | {"file": f"sources/{pdfPair['town']}.pdf"} for pdfPair in pdf_pairs(docs)]
    refs = {(pdfPair["town"], pdfPair["line"]): pdfPair for pdfPair in pdf}
    nobook = {}
    for member in panel(inventory, ("no workbook",)):
        for line in LINES:
            for year in (YEAR, YEAR - 1):
                value = pdf_value(refs.get((member["id"], line)), year)
                nobook[f"{member['id']}/{line}/{year}"] = (
                    dict(status="pdf", value=value, page=refs[member["id"], line]["page"], flags=["No workbook"])
                    if value is not None
                    else dict(status="no workbook", value=None, flags=["No workbook"])
                )
    write(blind() / "deterministic.json", base)
    write(blind() / "pdf.json", pdf)
    write(blind() / "nobook.json", nobook)
    seal("first", [blind() / fileName for fileName in ("deterministic.json", "pdf.json", "nobook.json")])
    return base


def rows():
    from sampaguita.model.trainingRows import rows_of
    from sampaguita.structure.cellReread import read_book
    from sampaguita.structure.workbookPanels import structure

    check_lock()
    check_seal("first")
    out = []
    for member in load(blind() / "inventory.json"):
        if member.get("book"):
            sheets, _ = read_book(blind() / member["book"])
            blocks, _ = structure(member, sheets, YEAR)
            out += rows_of(member, blocks, YEAR, None)
    for row in out:
        row.update(label=None, votes=None, pool="fresh")
    data = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in out).encode()
    put(work() / "rows.jsonl", data)
    return out


def run_sampaguita(scores):
    from sampaguita.accounting import workbookPipeline
    from sampaguita.model.faceStatementOntology import CLASS, EXPANDED
    from sampaguita.model.freshDecisions import decide, decide_sections
    from sampaguita.structure.cellReread import read_book
    from sampaguita.structure.workbookPanels import structure

    check_lock()
    check_seal("first")
    inventory = load(blind() / "inventory.json")
    base = load(blind() / "deterministic.json")
    rows = [json.loads(line) for line in (work() / "rows.jsonl").read_text(encoding="utf8").splitlines()]
    decisions, eligible = decide(rows, scores)
    sectionDecisions = decide_sections(rows, scores, respectRole=True)
    for rowId, sectionDecision in sectionDecisions.items():
        if rowId in decisions and not decisions[rowId].get("ood") and sectionDecision.get("section"):
            decisions[rowId]["pred_section"] = sectionDecision["section"]
            decisions[rowId]["pred_section_p"] = sectionDecision["p"]
    write(work() / "decisions.json", decisions)
    tiers = ("alias", "pattern", "model")
    out = dict(v25p={}, v25p_expanded={}, rules={}, rules_expanded={}, first_pass_expanded={})
    for member in inventory:
        if not member.get("book"):
            out["v25p"].update({slotKey: answer for slotKey, answer in base.items() if slotKey.startswith(member["id"] + "/")})
            out["rules"].update({slotKey: answer for slotKey, answer in base.items() if slotKey.startswith(member["id"] + "/")})
            continue
        sheets, raw = read_book(blind() / member["book"])
        blocks, _ = structure(member, sheets, YEAR)
        for block in blocks:
            if block.get("status") == "ok" and block["role"] in ("position", "performance"):
                for row in block["rows"]:
                    if not row["section"]:
                        predictedSection = (decisions.get(row["id"]) or {}).get("pred_section")
                        if predictedSection:
                            row["section"] = predictedSection
                            row["section_source"] = "model"
        workbookPipeline.annotate(blocks, decisions)
        decided = workbookPipeline.extract(member, blocks, base, raw, tiers, tuple(CLASS.values()), eligible, YEAR)
        out["v25p"].update(workbookPipeline.merge(member, base, decided, YEAR))
        wide = workbookPipeline.extract(member, blocks, base, raw, tiers, EXPANDED, eligible, YEAR)
        out["v25p_expanded"].update(workbookPipeline.expanded(member, wide, YEAR))
        plain, _ = structure(member, sheets, YEAR)
        decided = workbookPipeline.extract(member, plain, base, raw, ("alias", "pattern"), tuple(CLASS.values()), (), YEAR)
        out["rules"].update(workbookPipeline.merge(member, base, decided, YEAR))
        wide = workbookPipeline.extract(member, plain, base, raw, ("alias", "pattern"), EXPANDED, (), YEAR)
        out["rules_expanded"].update(workbookPipeline.expanded(member, wide, YEAR))
        for line in LINES:
            for year in (YEAR, YEAR - 1):
                baseAnswer = base[f"{member['id']}/{line}/{year}"]
                slotKey = f"{member['id']}/{CLASS[line]}/{year}"
                out["first_pass_expanded"][slotKey] = (
                    baseAnswer
                    if workbookPipeline.accepted(baseAnswer)
                    else dict(status="abstained", reason=baseAnswer.get("status", ""), cell="")
                )
        for cls in EXPANDED:
            if cls not in CLASS.values():
                for year in (YEAR, YEAR - 1):
                    out["first_pass_expanded"][f"{member['id']}/{cls}/{year}"] = dict(
                        status="abstained", reason="not read by the first pass", cell=""
                    )
    for name, answers in out.items():
        write(blind() / f"{name}.json", answers)
    seal(
        "second",
        [blind() / f"{outputName}.json" for outputName in out]
        + [Path(scores), work() / "rows.jsonl", work() / "decisions.json"],
    )
    return out


def slots(inventory):
    from sampaguita.model.faceStatementOntology import EXPANDED

    out = dict(highlights=[], expanded=[], pdf=[])
    for member in panel(inventory):
        for year in (YEAR, YEAR - 1):
            out["highlights"] += [f"{member['id']}/{line}/{year}" for line in LINES]
            out["expanded"] += [f"{member['id']}/{cls}/{year}" for cls in EXPANDED]
    for member in panel(inventory, ("no workbook",)):
        for year in (YEAR, YEAR - 1):
            out["pdf"] += [f"{member['id']}/{line}/{year}" for line in LINES]
    return out


def package(dest, instructions):
    check_seal("second")
    dest = Path(dest)
    inventory = load(blind() / "inventory.json")
    for member in panel(inventory, ("panel", "no workbook")):
        for field in ("book", "summary"):
            if field in member:
                target = dest / "sources" / Path(member[field]).name
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(blind() / member[field], target)
                assert sha(target) == member[field + "_sha"]
    municipalities = [
        dict(
            id=member["id"],
            province=member["province"],
            municipality=member["town"],
            stratum=member["stratum"],
            workbook=Path(member["book"]).name if "book" in member else None,
            summary=Path(member["summary"]).name if "summary" in member else None,
        )
        for member in panel(inventory, ("panel", "no workbook"))
    ]
    put(dest / "slots.json", canonical(dict(municipalities=municipalities, slots=slots(inventory))))
    put(dest / "AUDIT.md", instructions.encode())
    return dest


def reread_gold(goldPath):
    from sampaguita.core.shared import display
    from sampaguita.structure.cellReread import rawbook, reread

    check_seal("second")
    inventory = {member["id"]: member for member in load(blind() / "inventory.json")}
    gold = load(goldPath)
    put(blind() / "gold_submitted.json", Path(goldPath).read_bytes())
    want = slots(list(inventory.values()))
    raws, results, review, wide, pdfgold = {}, {}, {}, {}, {}
    for group in ("highlights", "expanded", "pdf"):
        for slotKey in want[group]:
            goldAnswer = (gold.get(group) or {}).get(slotKey)
            if goldAnswer is None:
                results[group, slotKey] = "missing from gold"
                continue
            if not goldAnswer.get("available"):
                results[group, slotKey] = "unavailable: " + str(goldAnswer.get("reason", ""))
                continue
            if group == "pdf":
                pdfgold[slotKey] = goldAnswer
                results[group, slotKey] = "pdf"
                continue
            member = inventory[slotKey.split("/")[0]]
            if member["id"] not in raws:
                raws[member["id"]] = dict(rawbook(blind() / member["book"]))
            cells = [goldAnswer["cell"]] + ([goldAnswer["alternate"]] if goldAnswer.get("alternate") else [])
            values = {cellAddress: reread(raws[member["id"]].get(goldAnswer["sheet"], {}).get(cellAddress)) for cellAddress in cells}
            valuesMatch = all(value is not None and display(value) == Decimal(str(goldAnswer["value"])) for value in values.values())
            results[group, slotKey] = "verified" if valuesMatch else "reread mismatch"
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
                (review if group == "highlights" else wide)[slotKey] = record
    keys = sorted(want["highlights"], key=lambda slotKey: digest("proof4-fresh|" + slotKey))
    draw = keys[:DRAWS]
    reviewed = [slotKey for slotKey in keys if slotKey in review][:DRAWS]
    rows = sorted(
        {(slotKey.split("/")[0], answer["sheet"], ROWS.sub("", answer["cell"])) for slotKey, answer in wide.items()},
        key=lambda rowKey: digest("proof4-fresh-rows|" + "|".join(rowKey)),
    )[:DRAWS]
    audit = dict(
        draw=draw,
        reviewed=reviewed,
        replacements=[slotKey for slotKey in reviewed if slotKey not in draw],
        unavailable=[slotKey for slotKey in draw if slotKey not in review],
        physical_rows=[list(physicalRow) for physicalRow in rows],
        label="AI-reviewed, pending independent sign-off",
    )
    write(blind() / "review.json", review)
    write(blind() / "expanded_review.json", wide)
    write(blind() / "pdf_review.json", pdfgold)
    write(blind() / "reread.json", {f"{group}|{slotKey}": result for (group, slotKey), result in sorted(results.items())})
    write(blind() / "audit.json", audit)
    files = [
        "gold_submitted.json",
        "review.json",
        "expanded_review.json",
        "pdf_review.json",
        "reread.json",
        "audit.json",
    ]
    seal("third", [blind() / fileName for fileName in files])
    return audit, Counter(result.split(":")[0] for result in results.values())


def upper(errors, trials, confidence=0.95):
    from scipy.stats import beta

    if trials == 0 or errors >= trials:
        return 1.0
    return float(beta.ppf(confidence, errors + 1, trials - errors))


def macro_classes(pairs, classes):
    classScores = []
    for accountClass in classes:
        truePositives = sum(actualClass == predictedClass == accountClass for actualClass, predictedClass in pairs)
        actual = sum(actualClass == accountClass for actualClass, _ in pairs)
        returned = sum(predictedClass == accountClass for _, predictedClass in pairs)
        if actual + returned:
            classScores.append(2 * truePositives / (actual + returned))
    return sum(classScores) / len(classScores) if classScores else 0.0


def assess_expanded(pred, gold, auditRows=None):
    rows = {}
    for slotKey, answer in pred.items():
        goldAnswer = gold.get(slotKey)
        accepted = bool(answer.get("cell") and answer.get("checked"))
        result = rows[slotKey] = dict(accepted=accepted, available=goldAnswer is not None)
        if accepted:
            same = (
                bool(goldAnswer)
                and answer["sheet"] == goldAnswer["sheet"]
                and ROWS.sub("", answer["cell"])
                in {ROWS.sub("", cellAddress) for cellAddress in (goldAnswer["cell"], goldAnswer.get("alternate") or goldAnswer["cell"])}
            )
            result.update(class_ok=same, wrong=not goldAnswer or Decimal(str(answer["value"])) != Decimal(goldAnswer["value"]))
    accepted = [result for result in rows.values() if result["accepted"]]
    return dict(
        slots=len(rows),
        available=sum(result["available"] for result in rows.values()),
        accepted=len(accepted),
        correct=sum(result["class_ok"] and not result["wrong"] for result in accepted),
        wrong=sum(result["wrong"] or not result["class_ok"] for result in accepted),
        unsupported=sum(not result["available"] for result in accepted),
    )


def bootstrap(ids, stat, seed=SEED, resampleCount=BOOT):
    import numpy as np

    randomGenerator = np.random.default_rng(seed)
    ids = list(ids)
    vals = []
    for _ in range(resampleCount):
        pick = [ids[drawnPosition] for drawnPosition in randomGenerator.integers(0, len(ids), len(ids))]
        statistic = stat(pick)
        if statistic is not None and not (isinstance(statistic, float) and math.isnan(statistic)):
            vals.append(statistic)
    if not vals:
        return None
    vals.sort()
    return [round(vals[int(0.025 * (len(vals) - 1))], 6), round(vals[int(0.975 * (len(vals) - 1))], 6)]


def score():
    from sampaguita.accounting.workbookPipeline import accepted
    from sampaguita.blindValidation.highlightScoring import assess, macro
    from sampaguita.model.faceStatementOntology import EXPANDED

    check_lock()
    for name in ("first", "second", "third"):
        check_seal(name)
    inventory = load(blind() / "inventory.json")
    members = panel(inventory)
    ids = [member["id"] for member in members]
    mine = set(ids)

    def keep(answers):
        return {slotKey: answer for slotKey, answer in answers.items() if slotKey.split("/")[0] in mine}

    gold = keep(load(blind() / "review.json"))
    audit = load(blind() / "audit.json")
    reviewed = set(audit["reviewed"])
    pdf = {(pdfRow["town"], pdfRow["line"]): pdfRow for pdfRow in load(blind() / "pdf.json")}
    preds = dict(
        first_pass=keep(load(blind() / "deterministic.json")),
        v25p=keep(load(blind() / "v25p.json")),
        rules=keep(load(blind() / "rules.json")),
    )
    planned = 10 * len(ids)
    out, rows = {}, {}
    for name, pred in preds.items():
        assessedRows, assessedMetrics = assess(pred, gold, pdf, reviewed)
        _, census = assess(pred, gold, pdf, set(gold))
        rows[name] = assessedRows
        clean = [
            slotKey
            for slotKey in reviewed
            if assessedRows.get(slotKey, {}).get("accepted") and not assessedRows[slotKey]["flags"] and not pred[slotKey].get("flags")
        ]
        assessedMetrics |= dict(
            planned=planned,
            available=len(gold),
            coverage_correct=round(assessedMetrics["correct"] / planned, 6) if planned else 0.0,
            coverage_decimal=round(assessedMetrics["source_checked"] / planned, 6) if planned else 0.0,
            coverage_available=round(assessedMetrics["correct"] / len(gold), 6) if gold else 0.0,
            false_accepts=sum(result["accepted"] and (result["wrong"] or not result["class_ok"]) for result in assessedRows.values()),
            flagged_wrong=sum(result["accepted"] and result["wrong"] and bool(result["flags"]) for result in assessedRows.values()),
            silent_rate=round(assessedMetrics["silent"] / assessedMetrics["unflagged"], 6) if assessedMetrics["unflagged"] else None,
            silent_upper=round(upper(assessedMetrics["silent"], assessedMetrics["unflagged"]), 6),
            silent_with_system_flags=sum(assessedRows[slotKey]["wrong"] for slotKey in clean),
            unflagged_with_system_flags=len(clean),
            abstentions=dict(
                Counter(answer.get("reason") or answer.get("status", "") for answer in pred.values() if not accepted(answer))
            ),
            census=dict(
                correct=census["correct"],
                macro=census["audit"]["macro"],
                wrong=census["wrong"],
                silent=census["silent"],
                unflagged=census["unflagged"],
            ),
        )
        out[name] = assessedMetrics
    firstPassAnswers, modelAnswers = out["first_pass"], out["v25p"]
    gain = dict(
        correct_pp=round(100 * (modelAnswers["correct"] - firstPassAnswers["correct"]) / planned, 4) if planned else 0.0,
        decimal_pp=round(100 * (modelAnswers["source_checked"] - firstPassAnswers["source_checked"]) / planned, 4)
        if planned
        else 0.0,
        headroom_recovery=round((modelAnswers["correct"] - firstPassAnswers["correct"]) / max(1, len(gold) - firstPassAnswers["correct"]), 6),
    )
    perMember = defaultdict(lambda: defaultdict(int))
    for name, assessedRows in rows.items():
        for slotKey, result in assessedRows.items():
            memberId = slotKey.split("/")[0]
            perMember[memberId][name + "_correct"] += bool(result["accepted"] and result["class_ok"] and not result["wrong"])
            perMember[memberId][name + "_decimal"] += bool(result["accepted"])
            if name == "v25p" and slotKey in reviewed and result["accepted"]:
                perMember[memberId]["unflagged"] += not result["flags"]
                perMember[memberId]["silent"] += bool(result["wrong"] and not result["flags"])
    pairs = defaultdict(list)
    for slotKey, result in rows["v25p"].items():
        if slotKey in reviewed and result["accepted"]:
            pairs[slotKey.split("/")[0]].append(
                (slotKey.split("/")[1] if result["class_ok"] else "other", slotKey.split("/")[1])
            )

    def correct_gain(pick):
        return 100 * sum(perMember[memberId]["v25p_correct"] - perMember[memberId]["first_pass_correct"] for memberId in pick) / (10 * len(pick))

    def decimal_gain(pick):
        return 100 * sum(perMember[memberId]["v25p_decimal"] - perMember[memberId]["first_pass_decimal"] for memberId in pick) / (10 * len(pick))

    def row_f1(pick):
        pickedPairs = [pair for memberId in pick for pair in pairs[memberId]]
        return macro(pickedPairs)["macro"] if pickedPairs else None

    def silent_rate(pick):
        unflagged = sum(perMember[memberId]["unflagged"] for memberId in pick)
        return sum(perMember[memberId]["silent"] for memberId in pick) / unflagged if unflagged else None

    intervals = (
        dict(
            correct_gain_pp=bootstrap(ids, correct_gain),
            decimal_gain_pp=bootstrap(ids, decimal_gain),
            macro_f1=bootstrap(ids, row_f1),
            silent_rate=bootstrap(ids, silent_rate),
        )
        if ids
        else {}
    )
    splits = {}
    for label, keyf in (
        ("province", lambda member: member["province"]),
        ("template", lambda member: "seen template" if member.get("template_seen") else "new template"),
    ):
        groups = defaultdict(list)
        for member in members:
            groups[keyf(member)].append(member["id"])
        splits[label] = {
            groupName: dict(
                municipalities=len(memberIds),
                first_pass=sum(perMember[memberId]["first_pass_correct"] for memberId in memberIds),
                v25p=sum(perMember[memberId]["v25p_correct"] for memberId in memberIds),
                planned=10 * len(memberIds),
            )
            for groupName, memberIds in sorted(groups.items())
        }
    splits["year"] = {
        str(year): {
            rowName: sum(
                result["accepted"] and result["class_ok"] and not result["wrong"]
                for slotKey, result in row.items()
                if slotKey.endswith(f"/{year}")
            )
            for rowName, row in rows.items()
        }
        for year in (YEAR, YEAR - 1)
    }
    wideGold = keep(load(blind() / "expanded_review.json"))
    expanded = {
        outputName: assess_expanded(keep(load(blind() / f"{outputName}.json")), wideGold)
        for outputName in ("first_pass_expanded", "rules_expanded", "v25p_expanded")
    }
    drawn = {tuple(physicalRow) for physicalRow in audit["physical_rows"]}
    rowPairs = defaultdict(list)
    for outputName in ("first_pass_expanded", "rules_expanded", "v25p_expanded"):
        pred = keep(load(blind() / f"{outputName}.json"))
        for slotKey, goldValue in wideGold.items():
            spot = (slotKey.split("/")[0], goldValue["sheet"], ROWS.sub("", goldValue["cell"]))
            if spot not in drawn:
                continue
            firstPassAnswers = pred.get(slotKey, {})
            same = accepted(firstPassAnswers) and firstPassAnswers["sheet"] == goldValue["sheet"] and ROWS.sub("", firstPassAnswers["cell"]) == spot[2]
            rowPairs[outputName].append((slotKey.split("/")[1], slotKey.split("/")[1] if same else "abstained or other"))
    for outputName, candidatePairs in rowPairs.items():
        expanded[outputName]["drawn_rows"] = len(drawn)
        expanded[outputName]["drawn_row_recall"] = round(sum(predictedRow == goldRow for predictedRow, goldRow in candidatePairs) / len(candidatePairs), 6) if candidatePairs else None
        expanded[outputName]["drawn_row_macro_f1"] = round(macro_classes(candidatePairs, EXPANDED), 6)
    nobookGold = load(blind() / "pdf_review.json")
    nobook = load(blind() / "nobook.json")
    noWorkbook = dict(
        municipalities=len(panel(inventory, ("no workbook",))),
        slots=len(nobook),
        read=sum(result["value"] is not None for result in nobook.values()),
        gold_available=len(nobookGold),
        correct=sum(
            result["value"] is not None
            and slotKey in nobookGold
            and Decimal(str(result["value"])) == Decimal(str(nobookGold[slotKey]["value"]))
            for slotKey, result in nobook.items()
        ),
    )
    provinces = sorted({member["province"] for member in members})
    gates = dict(
        fresh_pairs=dict(value=len(ids), required=">= 30", passed=len(ids) >= 30),
        provinces=dict(value=len(provinces), required=">= 3", passed=len(provinces) >= 3),
        audited=dict(value=len(reviewed), required=">= 300", passed=len(reviewed) >= 300),
        coverage=dict(
            value=gain,
            required="correct and Decimal gain >= +15 pp",
            passed=gain["correct_pp"] >= 15 and gain["decimal_pp"] >= 15,
        ),
        macro_f1=dict(
            value=modelAnswers["audit"]["macro"],
            required=">= 0.85 (2.5P, non-abstained audited)",
            passed=modelAnswers["audit"]["macro"] >= 0.85,
        ),
        silent=dict(
            value=modelAnswers["silent_rate"],
            upper=modelAnswers["silent_upper"],
            required="< 1.0%",
            passed=modelAnswers["silent_rate"] is not None and modelAnswers["silent_rate"] < 0.01,
        ),
    )
    if extra():
        gates = dict(
            note="extra panel: secondary benchmark, never gated; reference only", reference=gates
        )
    metrics = dict(
        systems=out,
        gain=gain,
        intervals=intervals,
        splits=splits,
        expanded=expanded,
        no_workbook=noWorkbook,
        gates=gates,
        provinces=provinces,
        municipalities=len(ids),
        label="AI-reviewed, pending independent sign-off",
        bootstrap=dict(B=BOOT, seed=SEED),
    )
    write(blind() / "metrics.json", metrics)
    write(blind() / "taxonomy.json", taxonomy(rows, preds, gold, load(blind() / "reread.json")))
    return metrics


def taxonomy(rows, preds, gold, reread):
    out = {}
    for name, row in rows.items():
        counts, wrong = Counter(), []
        for slotKey, result in sorted(row.items()):
            prediction = preds[name][slotKey]
            if slotKey not in gold:
                counts["unavailable: " + reread.get(f"highlights|{slotKey}", "not in gold")] += 1
            elif result["accepted"] and result["class_ok"] and not result["wrong"]:
                counts["correct"] += 1
            elif result["accepted"]:
                counts["wrong value or row"] += 1
                wrong.append(
                    dict(
                        slot=slotKey,
                        cell=prediction.get("cell"),
                        caption=prediction.get("labels"),
                        value=prediction.get("value"),
                        gold_cell=gold[slotKey]["cell"],
                        gold_value=gold[slotKey]["value"],
                        flags=result["flags"],
                        tier=prediction.get("evidence") or prediction.get("tier") or "first_pass",
                    )
                )
            else:
                counts["abstained: " + str(prediction.get("reason") or prediction.get("status", ""))] += 1
        out[name] = dict(counts=dict(sorted(counts.items())), wrong=wrong)
    return out


INSTRUCTIONS = Path("private-records/blind-audit-instructions.md")
XLRD = Path("artifacts/vendor/xlrd-2.0.2.zip")


def scores():
    return work() / "scores.npz"


def context():
    from sampaguita.readers.sheetFingerprint import worksheet_template_hash
    from sampaguita.structure.workbookPanels import PANEL, development_books

    developmentHashes = {sha(sourcePath) for sourcePath in (PANEL / "sources").iterdir() if sourcePath.is_file()}
    cagayan, cagayanTemplates, cagayanNames = set(), set(), set()
    with open("cache/sheets.jsonl", encoding="utf8") as sheetStream:
        for line in sheetStream:
            sheet = json.loads(line)
            cagayan.add(sheet["sha256"])
            cagayanNames.add(sheet.get("town", ""))
            if sheet["kind"] == "fs_workbook" and sheet.get("state", "visible") == "visible":
                cagayanTemplates.add(worksheet_template_hash(sheet))
    developmentTemplates = {
        worksheet_template_hash(sheet)
        for _, sheets, _ in development_books().values()
        for sheet in sheets
        if sheet.get("state", "visible") == "visible"
    }
    names = {member["town"] for member in load(PANEL / "inventory.json")}
    return (
        developmentHashes,
        cagayan,
        names,
        cagayanNames - {""},
        dict(development=developmentTemplates, cagayan=cagayanTemplates),
    )


def audit_package(dest):
    dest = Path(package(dest, INSTRUCTIONS.read_text(encoding="utf8")))
    tools = dest / "tools"
    tools.mkdir(exist_ok=True)
    if not (tools / XLRD.name).exists():
        shutil.copyfile(XLRD, tools / XLRD.name)
    return dest


def discover():
    from sampaguita.discovery.unknownCaptions import cluster, unknown_rows
    from sampaguita.structure.cellReread import read_book
    from sampaguita.structure.workbookPanels import group, structure

    if not (blind() / "metrics.json").exists():
        raise SystemExit("Discovery on the fresh panel is a post-scoring report: score first")
    decisions = load(work() / "decisions.json")
    rows = []
    for member in load(blind() / "inventory.json"):
        if member.get("book"):
            sheets, _ = read_book(blind() / member["book"])
            blocks, _ = structure(member, sheets, YEAR)
            rows += unknown_rows(blocks, decisions, member["id"], group(member))
    report = cluster(rows) | dict(scope="fresh blind panel, after scoring (report only)")
    write(blind() / "unknown_captions.json", report)
    return report


MODES = ("ingest", "first-pass", "rows", "v25p", "audit-package", "audit-import", "score", "discover")


def main(argv=None):
    import argparse

    from sampaguita.blindValidation.preBlindFreeze import verify

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument(
        "--inputs", type=Path, help="the quarantine folder written by the download agent"
    )
    parser.add_argument(
        "--metadata", type=Path, help="rename-only adapted metadata (protocol section 2)"
    )
    parser.add_argument("--dest", type=Path, help="the audit package folder")
    parser.add_argument("--gold", type=Path, help="the auditor's gold.json")
    parser.add_argument(
        "--extra", action="store_true", help="the secondary extra panel (protocol section 8)"
    )
    args = parser.parse_args(argv)
    if args.extra:
        use_extra()
    verify(full=args.mode == "ingest")
    if args.mode == "ingest":
        _, checks = ingest(args.inputs, *context(), metadata=args.metadata)
        print(json.dumps(checks, indent=1))
    elif args.mode == "first-pass":
        run_first_pass()
        print("first seal written")
    elif args.mode == "rows":
        print("rows", len(rows()))
    elif args.mode == "v25p":
        out = run_sampaguita(scores())
        print("second seal written", {outputName: len(outputValues) for outputName, outputValues in out.items()})
    elif args.mode == "audit-package":
        print("audit package", audit_package(args.dest))
    elif args.mode == "audit-import":
        audit, counts = reread_gold(args.gold)
        print("third seal written", len(audit["reviewed"]), dict(counts))
    elif args.mode == "score":
        metrics = score()
        print(json.dumps(dict(gates=metrics["gates"], gain=metrics["gain"], intervals=metrics["intervals"]), indent=1))
    elif args.mode == "discover":
        discovery = discover()
        print(discovery["captions"], "captions", discovery["rows"], "rows", len(discovery["clusters"]), "clusters")
