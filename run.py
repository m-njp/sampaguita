"""Sampaguita 2.5P: integrity checks, fresh blind validation, reading workbooks, the website, saved report audits, and verification tests.

python -B run.py                   run the verification tests
python -B run.py COMMAND [...]     run one command (listed below)
"""

import argparse
import multiprocessing
import os
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from sampaguita.commands import (
    answerKey,
    auditCommands,
    blindRun,
    cardReadings,
    downloads,
    integrity,
    liveWork,
    localRuntime,
    lookHere,
    modelTraining,
    qualityChecks,
    summaryMatching,
    website,
)

ROOT = Path(__file__).resolve().parent

COMMANDS = {
    "add-data": downloads.add_data,
    "fetch-model": downloads.fetch_model,
    "fetch-local-model": downloads.fetch_local_model,
    "llm-check": localRuntime.llm_check,
    "public-files": integrity.public_files,
    "check": integrity.check,
    "freeze": integrity.freeze,
    "disk-usage": integrity.disk_usage,
    "blind": blindRun.blind_step,
    "expanded-gold": blindRun.expanded_gold,
    "training-rows": modelTraining.training_rows,
    "challenge-rows": modelTraining.challenge_rows,
    "wording-rows": modelTraining.wording_rows,
    "wording-gates": modelTraining.wording_gates,
    "pack-model": modelTraining.pack_model,
    "classifier": modelTraining.classifier,
    "reader-pages": modelTraining.reader_pages,
    "reader": modelTraining.reader,
    "reader-challenges": modelTraining.reader_challenges,
    "observations": answerKey.observations,
    "observation-types": answerKey.observation_types,
    "town-history": answerKey.town_history,
    "answer-key": answerKey.compare_answers,
    "owner-questions": answerKey.owner_questions,
    "teach-page": answerKey.teach_page,
    "feedback": answerKey.feedback,
    "develop": modelTraining.develop,
    "broken-totals": qualityChecks.broken_totals,
    "stress-test": qualityChecks.stress_test,
    "graph-benchmark": qualityChecks.graph_benchmark,
    "restatement-audit": auditCommands.restatement_audit,
    "lead-briefs": auditCommands.lead_briefs,
    "audit-chat": auditCommands.audit_chat,
    "gates": modelTraining.gates,
    "learning-gates": modelTraining.learning_gates,
    "explain": modelTraining.explain,
    "unknown-captions": modelTraining.unknown_captions,
    "read-figures": lookHere.read_figures,
    "where-to-look": lookHere.where_to_look,
    "summary-gaps": lookHere.summary_gaps,
    "statement-checks": lookHere.statement_checks,
    "matcher-rows": summaryMatching.matcher_rows,
    "matcher": summaryMatching.matcher,
    "matcher-bar": summaryMatching.matcher_bar,
    "analyse": lookHere.analyse,
    "website": website.website,
    "live": liveWork.live,
    "step": liveWork.step,
    "with-card": cardReadings.with_card,
}


def arguments():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="commands: " + ", ".join(COMMANDS),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--ledgers",
        action="store_true",
        help="verify original workbooks and run the three Decimal checks",
    )
    mode.add_argument(
        "--transfers", action="store_true", help="review transfers using the verified caches"
    )
    mode.add_argument(
        "--audit", action="store_true", help="check saved reports against source pages and evidence"
    )
    mode.add_argument("--tests", action="store_true", help="test the saved results without rebuilding")
    mode.add_argument(
        "--verify", action="store_true", help="check the saved revision ZIP with standard Python"
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="verify the answer key seal, the model weights and the pre-blind freeze",
    )
    mode.add_argument(
        "--blind",
        nargs=argparse.REMAINDER,
        metavar="MODE",
        help="fresh blind validation step: ingest, first-pass, rows, v25p, audit-package, audit-import, score, discover",
    )
    options = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O so source checks remain enabled")
    return options


def check_environment():
    for requirement in Path("requirements.txt").read_text().splitlines():
        name, expected = requirement.split("==")
        try:
            if version(name) == expected:
                continue
        except PackageNotFoundError:
            pass
        raise SystemExit(f"Expected {requirement}. Run Install.cmd.")


def run_tests(*targets):
    print("Running verification tests", flush=True)
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            *(targets or ("verification/tests",)),
        ],
        check=True,
    )


def main():
    os.chdir(ROOT)
    if len(sys.argv) > 1 and sys.argv[1] in COMMANDS:
        COMMANDS[sys.argv[1]](sys.argv[2:])
        return
    options = arguments()
    if options.ledgers:
        from sampaguita.accounting.ledgerReplay import run

        run()
        return
    if options.verify:
        from verification.packageReview import verify_package

        verify_package()
        return
    if options.check:
        integrity.check([])
        return
    if options.blind is not None:
        blindRun.blind_step(options.blind)
        return
    check_environment()
    if options.audit:
        run_tests("verification/tests/testResults.py", "verification/tests/testIntegrity.py")
        return
    if options.transfers:
        from sampaguita.accounting import fundReview

        fundReview.run()
        return
    run_tests()


if multiprocessing.current_process().name == "MainProcess":
    main()
