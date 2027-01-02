import argparse
import csv
import hashlib
import io
import json
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

TOWNS = Path("data/towns")
REGION_ONE = Path("results/regionOnePanel")
LOCAL_MODEL = Path("artifacts/qwen3.5-4b")
MODEL_HOST = "https://huggingface.co"
REPORT_TYPES = {".pdf", ".xls", ".xlsx", ".zip"}
LARGEST_REPORT = 300_000_000


def plain(text):
    letters = unicodedata.normalize("NFKD", text)
    return "".join(letter for letter in letters if letter.isalnum()).lower()


def sha(content):
    return hashlib.sha256(content).hexdigest()


def open_url(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; dataset-fetch)"})
    return urllib.request.urlopen(request, timeout=60)


def town_files():
    for name in ("finances/documents.csv", "financial-statements/index.csv"):
        with (TOWNS / name).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                yield dict(
                    town=row.get("town") or row["municipality"],
                    year=int(row.get("fiscal_year") or row["report_year"]),
                    target=TOWNS / row["file"],
                    sha256=row["sha256"],
                    url=row["source_url"],
                )


def region_one_files():
    links = json.loads((REGION_ONE / "downloads.json").read_text(encoding="utf8"))
    for record in json.loads((REGION_ONE / "inventory.json").read_text(encoding="utf8")):
        for link, target, expected in (("id", "book", "book_sha"), ("pdf", "summary", "summary_sha")):
            if target not in record or expected not in record:
                continue
            yield dict(
                town=record["town"],
                year=2024,
                target=REGION_ONE / record[target],
                sha256=record[expected],
                url=links[str(record[link])]["url"],
            )


def contained_files(content, depth=0):
    yield content
    if depth > 2 or not content.startswith(b"PK\x03\x04"):
        return
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if "[Content_Types].xml" in archive.namelist():
                return
            for member in archive.infolist():
                if not member.is_dir() and member.file_size <= LARGEST_REPORT:
                    yield from contained_files(archive.read(member), depth + 1)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return

def save_new(target, content):
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    partial.write_bytes(content)
    partial.rename(target)


def file_downloads(records, folder):
    wanted = {}
    for record in records:
        if not record["target"].exists():
            wanted.setdefault(record["sha256"], []).append(record["target"])
    saved = []
    for path in sorted(Path(folder).iterdir()):
        if not path.is_file() or path.suffix.lower() not in REPORT_TYPES or path.stat().st_size > LARGEST_REPORT:
            continue
        for content in contained_files(path.read_bytes()):
            for target in wanted.pop(sha(content), []):
                save_new(target, content)
                saved.append(target)
    return saved


def add_data(arguments):
    parser = argparse.ArgumentParser(
        prog="run.py add-data",
        description="List the official COA links of the missing files. With --from, file the downloads into place.",
    )
    parser.add_argument("--town")
    parser.add_argument("--year", type=int)
    parser.add_argument("--region-one", action="store_true", help="the 33 Region I towns used in development")
    parser.add_argument("--from", dest="folder", help="folder holding the files you downloaded")
    options = parser.parse_args(arguments)
    records = [
        record
        for record in (region_one_files() if options.region_one else town_files())
        if (not options.town or plain(record["town"]) == plain(options.town))
        and (not options.year or record["year"] == options.year)
    ]
    if not records:
        raise SystemExit("No recorded file matches")
    if options.folder:
        for target in file_downloads(records, options.folder):
            print("saved", target.as_posix())
    missing = [record for record in records if not record["target"].exists()]
    for url in dict.fromkeys(record["url"] for record in missing):
        print(url)
    print(f"{len(records) - len(missing)} of {len(records)} files are in place")

def fetch_model_file(url, target, expected):
    hasher = hashlib.sha256()
    partial = target.with_name(target.name + ".part")
    with open_url(url) as response, partial.open("wb") as stream:
        while chunk := response.read(1 << 20):
            hasher.update(chunk)
            stream.write(chunk)
    if hasher.hexdigest() != expected:
        partial.unlink()
        raise SystemExit(f"{target.name}: the download does not match the recorded hash and was removed")
    partial.rename(target)


def unpack_listed(archivePath, folder, holds):
    with zipfile.ZipFile(archivePath) as archive:
        for name, (expected, _) in holds.items():
            if (folder / name).exists():
                continue
            content = archive.read(name)
            if sha(content) != expected:
                raise SystemExit(f"{archivePath.name}: {name} does not match the recorded hash and was not unpacked")
            save_new(folder / name, content)


def fetch_local_model(arguments):
    argparse.ArgumentParser(
        prog="run.py fetch-local-model", description="Download Qwen3.5-4B, 4.2 GB, and the llama.cpp server that runs it on this computer, 0.7 GB"
    ).parse_args(arguments)
    source = json.loads((LOCAL_MODEL / "source.json").read_text(encoding="utf8"))
    for name, expected in source["files"].items():
        target = LOCAL_MODEL / name
        if target.exists():
            print("already here", name)
            continue
        print(f"downloading {name}, {source['bytes'][name]:,} bytes", flush=True)
        fetch_model_file(f"{MODEL_HOST}/{source['repo']}/resolve/{source['revision']}/{name}", target, expected)
    folder = LOCAL_MODEL / "server"
    for archive in source["server"]["archives"]:
        if all((folder / name).exists() for name in archive["holds"]):
            print("already here", archive["name"])
            continue
        print(f"downloading {archive['name']}, {archive['bytes']:,} bytes", flush=True)
        archivePath = LOCAL_MODEL / archive["name"]
        try:
            fetch_model_file(archive["url"], archivePath, archive["sha256"])
            unpack_listed(archivePath, folder, archive["holds"])
        finally:
            archivePath.unlink(missing_ok=True)
    print("The local model is complete. Check it with: run.py llm-check")
