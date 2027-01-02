import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile, is_zipfile

from sampaguita.blindValidation.blindFiles import EXTRA, PAIR, blind, extra, write
from sampaguita.blindValidation.expandedGoldAudit import load, put
from sampaguita.core.shared import sha

PROTOCOL = Path("private-records/blind-validation-protocol.md")
MANIFEST = "manifest.csv"
KINDS = ("summary", "archive", "workbook")
PREFIX = "sampaguita-phase4-fresh-v1"
PER_PROVINCE, EXAMINE, MINIMUM, TARGET = 10, 20, 5, 50
SPREADSHEET = (".xls", ".xlsx", ".xlsm")
OLD_EXCEL = bytes.fromhex("D0CF11E0")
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


def draw_key(*names):
    kind = "municipality" if len(names) > 1 else "province"
    return hashlib.sha256("|".join((PREFIX, kind, *(name.strip() for name in names))).encode()).hexdigest()


def field(document, name):
    low = {key.lower(): value for key, value in document.items()}
    return next((low[alias] for alias in KEYS[name] if low.get(alias) not in (None, "")), None)


def flatten(value, context=None, key=None):
    context = dict(context or {})
    if isinstance(value, list):
        for item in value:
            yield from flatten(item, context)
    if not isinstance(value, dict):
        return
    nested = {name: item for name, item in value.items() if isinstance(item, (dict, list))}
    scalars = {name: item for name, item in value.items() if name not in nested}
    context |= {name: found for name in ("province", "region") if (found := field(scalars, name)) is not None}
    if field(scalars, "municipality"):
        isUnnumbered = key is not None and field(scalars, "doc") is None
        yield context | {name.lower(): item for name, item in scalars.items()} | (dict(doc_id=key) if isUnnumbered else {})
        context["municipality"] = field(scalars, "municipality")
    for name, item in nested.items():
        yield from flatten(item, context, name)


def documents(meta):
    grouped = defaultdict(list)
    for document in flatten(meta):
        record = {name: field(document, name) for name in KEYS}
        if record["municipality"] and record["province"] and (record["file"] or record["url"]):
            record["doc"] = str(record["doc"] or record["url"] or record["file"])
            grouped[str(record["province"]).strip(), str(record["municipality"]).strip()].append(record)
    if not grouped:
        raise ValueError("No document records with municipality, province and file were found")
    return grouped


def listing(meta):
    towns, regions = defaultdict(set), {}
    for document in flatten(meta):
        province, town = field(document, "province"), field(document, "municipality")
        if province and town:
            towns[str(province).strip()].add(str(town).strip())
            regions[str(province).strip()] = field(document, "region")
    return towns, regions


def manifest(source):
    grouped = defaultdict(list)
    with open(Path(source) / MANIFEST, encoding="utf-8-sig", newline="") as stream:
        for position, row in enumerate(csv.DictReader(stream), 1):
            row = {column.strip().lower(): (value or "").strip() for column, value in row.items() if column}
            kind, file = row.get("kind", "").lower(), row.get("file")
            if not (row.get("province") and row.get("municipality") and file):
                raise ValueError(f"{MANIFEST} row {position + 1}: province, municipality and file are required")
            if kind and kind not in KINDS:
                raise ValueError(f"{MANIFEST} row {position + 1}: kind must be one of {KINDS}")
            record = dict(doc=f"extra-{position}", file=file, kind=kind or None, sha256=row.get("sha256") or None, title=file)
            grouped[row["province"], row["municipality"]].append(record)
    return grouped


def kind_of(document):
    if document["kind"] in KINDS:
        return document["kind"]
    text = " ".join(str(document.get(name) or "") for name in ("kind", "title", "file", "url")).lower()
    isArchive = Path(str(document["file"] or "")).suffix.lower() == ".zip" or re.search(r"\baar\b|audit report|part", text)
    return "summary" if "summary" in text else "archive" if isArchive else None


def names_in(path, kind):
    with path.open("rb") as stream:
        head = stream.read(4)
    if kind == "archive" and is_zipfile(path):
        with ZipFile(path) as package:
            return package.namelist()
    isBook = path.suffix.lower() in SPREADSHEET and (head[:2] == b"PK" or head == OLD_EXCEL)
    isRight = head == b"%PDF" if kind == "summary" else kind == "workbook" and isBook
    return [path.name] if isRight else None


def statement_book(names):
    books = [name for name in names if Path(name).suffix.lower() in SPREADSHEET and re.search("fs|financial", Path(name).stem, re.I)]
    named = [name for name in books if "fs" in Path(name).stem.lower()] if len(books) > 1 else books
    return named[0] if len(named) == 1 else None, len(books) > 1


def classify(inputs, docs):
    found, bad = {kind: [] for kind in KINDS}, []
    for document in docs:
        kind = kind_of(document)
        if not kind:
            continue
        name = Path(str(document["file"] or "")).name
        path = next((place for place in (inputs / "files" / name, inputs / name) if name and place.is_file()), None)
        digest = path and sha(path)
        isSame = path and str(document["sha256"] or digest).lower() == digest
        names = names_in(path, kind) if isSame else None
        if names is None:
            reason = "missing" if not path else "not a valid " + kind if isSame else "hash mismatch"
            bad.append(dict(doc=document["doc"], kind=kind, reason=reason))
        else:
            found[kind].append(dict(doc=document["doc"], path=path, sha256=digest, names=names))
    holders = found["archive"] + found["workbook"]
    book, hasSeveral = statement_book([name for holder in holders for name in holder["names"]])
    pdf = min(found["summary"], key=lambda summary: summary["sha256"], default=None)
    isComplete = pdf and holders and all(problem["kind"] == "summary" for problem in bad)
    return dict(
        cls=("complete pair" if pdf else "workbook only") if book else "multiple workbooks" if hasSeveral else "no workbook" if isComplete else "unavailable",
        member=book,
        source=next((holder["path"] for holder in holders if book in holder["names"]), None),
        pdf=pdf and pdf["path"],
        bad=bad,
        archives=[dict(doc=archive["doc"], sha256=archive["sha256"], members=archive["names"]) for archive in found["archive"]],
    )


def walk(provinces, classes):
    order, contributing, total = [], [], 0
    for province in sorted(provinces, key=draw_key):
        if total >= TARGET:
            break
        capacity, pairs, entries = min(PER_PROVINCE, TARGET - total), 0, []
        for town in sorted(provinces[province], key=lambda town: draw_key(province, town))[:EXAMINE]:
            if pairs >= capacity:
                break
            cls = classes[province, town]["cls"] if (province, town) in classes else "unavailable"
            entries.append(dict(province=province, municipality=town, rank=len(order) + len(entries) + 1, cls=cls))
            pairs += cls == "complete pair"
        isCounted = pairs >= min(MINIMUM, capacity)
        order += [entry | dict(province_status="contributing" if isCounted else "insufficient") for entry in entries]
        if isCounted:
            contributing.append(province)
            total += pairs
    return order, contributing, total


def drawn_towns(inputs, source):
    docs = manifest(source) if extra() else documents(load(source / "downloads.json"))
    classes = {place: classify(inputs, group) for place, group in docs.items()}
    if not extra():
        provinces, regions = listing(load(source / "listing.json"))
        return docs, classes, regions, *walk(provinces, classes)
    order = [
        dict(province=province, municipality=town, rank=rank, cls=classes[province, town]["cls"], province_status="extra")
        for rank, (province, town) in enumerate(sorted(docs, key=lambda place: draw_key(*place)), 1)
    ]
    return docs, classes, {}, order, sorted({province for province, _ in docs}), sum(entry["cls"] == "complete pair" for entry in order)


def keep_source(member, name, suffix, data):
    member[name] = f"sources/{member['id']}.{suffix}"
    put(blind() / member[name], data)
    member[f"{name}_sha"] = sha(blind() / member[name])


def keep_book(member, chosen, known):
    from sampaguita.readers.sheetFingerprint import worksheet_template_hash
    from sampaguita.structure.cellReread import read_book

    data = chosen["source"].read_bytes()
    if chosen["source"].name != chosen["member"]:
        with ZipFile(chosen["source"]) as package:
            data = package.read(chosen["member"])
    suffix = "xlsx" if data[:2] == b"PK" else "xls" if data[:4] == OLD_EXCEL else None
    if not suffix:
        member["problems"].append(dict(kind="archive", reason="workbook member is not XLS or XLSX"))
        member["stratum"] = member["cls"] = "unreadable workbook"
        return
    member["member"] = chosen["member"]
    keep_source(member, "book", suffix, data)
    sheets, _ = read_book(blind() / member["book"])
    member["templates"] = sorted({worksheet_template_hash(sheet) for sheet in sheets if sheet["state"] == "visible"})
    member["template_seen"] = any(places["templates"] & set(member["templates"]) for places in known.values())


def take_member(entry, chosen, docs, region, known):
    province, town, cls = entry["province"], entry["municipality"], entry["cls"]
    isShort = entry["province_status"] == "insufficient"
    member = dict(
        id=draw_key(province, town)[:12],
        province=province,
        town=town,
        region=region,
        rank=entry["rank"],
        cls=cls,
        province_status=entry["province_status"],
        docs=sorted(document["doc"] for document in docs),
        problems=chosen.get("bad", []),
        archives=chosen.get("archives", []),
        stratum=cls if cls != "complete pair" else "insufficient province" if isShort else PAIR,
    )
    if chosen.get("member"):
        keep_book(member, chosen, known)
    if chosen.get("pdf"):
        keep_source(member, "summary", "pdf", chosen["pdf"].read_bytes())
    return member


def check_sources(inventory, known, contributing, total):
    holders = defaultdict(list)
    for member in inventory:
        for name in ("book_sha", "summary_sha"):
            if name in member:
                holders[member[name]].append(member["id"])
    towns, templates = {member["town"] for member in inventory}, [set(member.get("templates", [])) for member in inventory]
    checks = dict(
        duplicate_sources={digest: ids for digest, ids in holders.items() if len(ids) > 1},
        name_collisions={panel: sorted(towns & places["names"]) for panel, places in known.items()},
        template_overlap=dict(books=sum(map(bool, templates)))
        | {f"with_{panel}_template": sum(bool(found & places["templates"]) for found in templates) for panel, places in known.items()},
        contributing=contributing,
        panel_pairs=total,
        strata=dict(Counter(member["stratum"] for member in inventory)),
        provinces={name: dict(Counter(member["stratum"] for member in inventory if member["province"] == name)) for name in contributing},
    )
    return checks | {f"{panel}_hash_overlap": sorted(places["hashes"] & set(holders)) for panel, places in known.items()}


def exclude_repeats(inventory, checks):
    repeated = {ident for ids in checks["duplicate_sources"].values() for ident in ids}
    for member in inventory:
        if member["id"] in repeated and member["stratum"] == PAIR:
            member["stratum"] = "excluded duplicate source"
        if member.get("book_sha") in checks["development_hash_overlap"] + checks["cagayan_hash_overlap"]:
            member["stratum"] = "excluded known source"


def ingest(inputs, known, metadata=None):
    inputs = Path(inputs)
    source = Path(metadata or inputs)
    docs, classes, regions, order, contributing, total = drawn_towns(inputs, source)
    inventory = []
    for entry in order:
        place = entry["province"], entry["municipality"]
        inventory.append(take_member(entry, classes.get(place, {}), docs.get(place, []), regions.get(place[0]), known))
    checks = check_sources(inventory, known, contributing, total)
    exclude_repeats(inventory, checks)
    if extra():
        main = EXTRA["blind"].parent / "inventory.json"
        mainSources = {member.get(name) for member in (load(main) if main.exists() else []) for name in ("book_sha", "summary_sha")} - {None}
        checks["main_panel_overlap"] = sorted(member["id"] for member in inventory if member.get("book_sha") in mainSources)
        checks["panel"] = "extra (secondary, never gated)"
    write("inventory", inventory)
    write("ingest_checks", checks)
    files = [PROTOCOL, blind() / "inventory.json", blind() / "ingest_checks.json"]
    files += [blind() / member[name] for member in inventory for name in ("book", "summary") if name in member]
    lock = {path.as_posix(): sha(path) for path in files}
    for name, folder in dict(inputs=inputs, metadata=source).items():
        if name == "inputs" or (source != inputs and not extra()):
            lock |= {f"{name}/{path.name}": sha(path) for path in folder.glob("*") if path.is_file()}
    write("lock", lock)
    return inventory, checks


def known_sources():
    from sampaguita.readers.sheetFingerprint import worksheet_template_hash
    from sampaguita.structure.workbookPanels import CACHE, PANEL, development_books

    def templates_of(sheets):
        return {worksheet_template_hash(sheet) for sheet in sheets if sheet.get("state", "visible") == "visible"}

    cagayan = dict(hashes=set(), names=set(), templates=set())
    with open(CACHE, encoding="utf8") as stream:
        for sheet in map(json.loads, stream):
            cagayan["hashes"].add(sheet["sha256"])
            cagayan["names"] |= {sheet.get("town")} - {None, ""}
            cagayan["templates"] |= templates_of([sheet]) if sheet["kind"] == "fs_workbook" else set()
    development = dict(
        hashes={sha(path) for path in (PANEL / "sources").iterdir() if path.is_file()},
        names={member["town"] for member in load(PANEL / "inventory.json")},
        templates=templates_of(sheet for _, sheets, _ in development_books().values() for sheet in sheets),
    )
    return dict(development=development, cagayan=cagayan)
