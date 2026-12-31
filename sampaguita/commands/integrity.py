"""Integrity commands: the pre-blind freeze, the answer key seal, the disk budget."""

import json


def check(arguments):
    """run.py check (same as --check): answer key seal, model weights, pre-blind freeze."""
    from sampaguita.blindValidation.expandedGoldAudit import OUT, check_seal
    from sampaguita.blindValidation.preBlindFreeze import FREEZE, weights
    from sampaguita.blindValidation.preBlindFreeze import verify as verify_freeze
    from sampaguita.core.movedPaths import current_path

    seal = {current_path(sealedPath).as_posix(): sealedHash for sealedPath, sealedHash in check_seal().items()}
    report = dict(expanded_gold_seal=seal[(OUT / "expanded_gold.json").as_posix()])
    report["model_weights"] = weights()["revision"]
    report["freeze"] = verify_freeze(full=True) if FREEZE.exists() else "not written yet"
    print(json.dumps(report, indent=1))


def freeze(arguments):
    """run.py freeze write|verify"""
    from sampaguita.blindValidation.preBlindFreeze import DIGEST, verify, write

    if arguments == ["write"]:
        manifest = write()
        print("Freeze", len(manifest["files"]), "files", DIGEST.read_text(encoding="utf8").split()[0])
    elif arguments == ["verify"]:
        print(json.dumps(verify(), indent=1))
    else:
        raise SystemExit("usage: run.py freeze write|verify")


def disk_usage(arguments):
    """run.py disk-usage"""
    from verification.checks.diskUsage import LIMIT, measure

    result = measure()
    print(json.dumps(result, indent=2))
    if result["whole_sibling"]["allocated_bytes"] > LIMIT:
        raise SystemExit("Allocated file data exceeds the disk budget")


def public_files(arguments):
    """run.py public-files"""
    from verification.checks.publicFiles import check as check_public_files

    check_public_files()
