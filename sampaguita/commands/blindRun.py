"""Fresh blind validation commands and the expanded gold audit."""


def blind_step(arguments):
    """run.py blind MODE [options] (same as --blind): ingest, first-pass, rows, v25p, audit-package, audit-import, score, discover"""
    from sampaguita.blindValidation.freshBlindRun import main

    main(arguments)


def expanded_gold(arguments):
    """run.py expanded-gold --package | --import GOLD"""
    from sampaguita.blindValidation.expandedGoldAudit import main

    main(arguments)
