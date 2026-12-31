"""Run with Python 3.10+ in the extracted evidence folder. Standard library only."""

import csv
import hashlib
from decimal import Decimal
from pathlib import Path


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as fileStream:
        return list(csv.DictReader(fileStream))


def exact(first, second):
    return bool(first and second and Decimal(first) == Decimal(second))


def printed(cell):
    return cell["page"] == cell["parsed_page"] and all(
        exact(cell[field], cell["parsed_" + field]) for field in ("left", "right", "change")
    )


def assigned(check):
    # All twelve selected source tables visibly place the reporting year on the left.
    if not check["parsed_current"] and not check["parsed_prior"]:
        return "held"
    if (
        check["page"] == check["parsed_page"]
        and exact(check["left"], check["parsed_current"])
        and exact(check["right"], check["parsed_prior"])
    ):
        return "matches header"
    return "differs"


def statistics(folder):
    checks = rows(folder / "visual_checks.csv")
    cells = rows(folder / "cell_checks.csv")
    pairs = rows(folder / "pdf_checks.csv")
    tests = rows(folder / "pdf_controls.csv") + rows(folder / "book_controls.csv")
    result = {
        "Printed page and three amounts": (sum(map(printed, checks)), len(checks)),
        "Year assignments matching visible headers": (
            sum(assigned(check) == "matches header" for check in checks),
            len(checks),
        ),
        "Sample held for review": (sum(assigned(check) == "held" for check in checks), len(checks)),
        "Same direct rounding of XML and workbook reader": (
            sum(exact(cell["reread"], cell["direct_xml"]) for cell in cells),
            len(cells),
        ),
        "Displayed amount matches direct cell rounding": (
            sum(exact(cell["reread"], cell["value"]) for cell in cells),
            len(cells),
        ),
        "Archive pairs assigned": (sum(bool(pair["current"] and pair["prior"]) for pair in pairs), len(pairs)),
        "Agreement with older readings where both assigned": (
            sum(
                exact(pair["current"], pair["old_current"]) and exact(pair["prior"], pair["old_prior"])
                for pair in pairs
            ),
            sum(all(pair[field] for field in ("current", "prior", "old_current", "old_prior")) for pair in pairs),
        ),
        "Controlled checks with expected outcome": (
            sum(test["outcome"] in ("correct", "safe hold") for test in tests),
            len(tests),
        ),
    }
    return result


def verify(folder):
    for line in (folder / "SHA256SUMS.txt").read_text(encoding="utf8").splitlines():
        digest, name = line.split("  ", 1)
        if Path(name).name != name or hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise ValueError("Checksum failed for " + name)
    for label, (count, total) in statistics(folder).items():
        print(f"{label}   {count:,} / {total:,}")


if __name__ == "__main__":
    verify(Path(__file__).resolve().parent)
