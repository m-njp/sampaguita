from dataclasses import dataclass

LONG_NAMES = ("Total Assets", "Total Liabilities", "Total Government Equity", "Total Income", "Total Expenses")
SHORT_NAMES = ("Assets", "Liabilities", "Govt. Equity", "Income", "Expense")
ALL_ASSETS = "Total Liabilities and Net Assets/Equity"


@dataclass(frozen=True)
class ReplayCase:
    name: str
    town: str
    year: int
    shows: str
    total: str
    comparedYear: int
    captions: tuple = SHORT_NAMES
    page: int = 1
    comparedPages: tuple = (1, 1)


CASES = (
    ReplayCase("tuao2022", "Tuao", 2022, "broken total", "Total Current Liabilities", 2021, LONG_NAMES),
    ReplayCase("santaTeresita2014", "Santa Teresita", 2014, "broken total", "TOTAL LIABILITIES & EQUITY", 2014, page=2, comparedPages=(2, 1)),
    ReplayCase("santoNino2018", "Santo Niño", 2018, "different print", ALL_ASSETS, 2018, LONG_NAMES[:3]),
    ReplayCase("ballesteros2019", "Ballesteros", 2019, "lines held back", "Total Current Assets", 2019),
    ReplayCase("abulug2022", "Abulug", 2022, "no discrepancy", ALL_ASSETS, 2022),
)


def check(case, content):
    first, second = content["finding"]["columns"]
    heldBack = [row for row in content["rows"] if row["model"] and not row["model"]["accepted"]]
    allHold = all(equation["holds"] for equation in content["equations"])
    sameInBoth = not any(float(line["gap"]) for line in content["compared"]["lines"])
    samePrint = not any(float(figure["gap"]) for figure in content["pdf"]["figures"])
    shown = {
        "broken total": not first["holds"] and second["holds"] and samePrint,
        "different print": not first["holds"] and second["holds"] and allHold and not samePrint,
        "lines held back": bool(heldBack) and allHold and samePrint,
        "no discrepancy": not heldBack and first["holds"] and second["holds"] and allHold and sameInBoth and samePrint,
    }
    if not shown[case.shows]:
        raise SystemExit(f"{case.town} {case.year} no longer shows: {case.shows}. Choose another case.")
    return content
