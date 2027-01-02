from pathlib import Path

from sampaguita.blindValidation.expandedGoldAudit import YEARS, canonical, load, put
from sampaguita.core.shared import sha
from sampaguita.model.faceStatementOntology import EXPANDED, HIGHLIGHTS

PATHS = dict(blind=Path("results/dashboard/blind"), work=Path("artifacts/model/blind"))
EXTRA = {name: path / "extra" for name, path in PATHS.items()}
YEAR = YEARS[0]
PAIR, NO_BOOK = "panel", "no workbook"


def use_extra():
    PATHS.update(EXTRA)


def extra():
    return PATHS["blind"] == EXTRA["blind"]


def blind():
    return PATHS["blind"]


def work():
    return PATHS["work"]


def saved(name):
    return load(blind() / f"{name}.json")


def write(name, value):
    put(blind() / f"{name}.json", canonical(value))


def seal(name, files):
    write(name, {path.as_posix(): sha(path) for path in files})


def check_seal(name):
    for path, recorded in saved(name).items():
        if not path.startswith(("inputs/", "metadata/")):
            assert sha(path) == recorded, path


def members(*strata):
    return [member for member in saved("inventory") if member["stratum"] in strata]


def slots():
    def of_each(stratum, lines):
        return [f"{member['id']}/{line}/{year}" for member in members(stratum) for year in YEARS for line in lines]

    return dict(highlights=of_each(PAIR, HIGHLIGHTS), expanded=of_each(PAIR, EXPANDED), pdf=of_each(NO_BOOK, HIGHLIGHTS))
