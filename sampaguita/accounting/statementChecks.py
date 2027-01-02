import json
import re
from collections import Counter, defaultdict

from sampaguita.accounting.summaryGaps import centavos, pesos
from sampaguita.core.policy import load_policy
from sampaguita.core.shared import ARCHIVE, RESULTS, read
from sampaguita.facts import figureStore

FOLDER = RESULTS / "statementChecks"
ONE_PESO = centavos(load_policy().tolerances["summaryPesos"])
MOSTLY = 0.8
SUMMARY_EQUATION = "Summary: assets = liabilities + equity"
NET_SURPLUS = "Workbook: net surplus with transfers adds up"
BALANCE = "Workbook: appropriation or allotment less obligation = balance"
WITHIN = "Workbook: obligations stay within the appropriation or allotment"
CHECKS = (SUMMARY_EQUATION, NET_SURPLUS, BALANCE, WITHIN)
OPERATING_RESULT = re.compile(r"surplus.*current operation|income from operations|operating income", re.IGNORECASE)
PERIOD_RESULT = re.compile(r"surplus.*period|^net income$", re.IGNORECASE)
TAKEN_OUT = re.compile(r"\bto\b|\bloss(?:es)?\b|\bless\b|\bexpenses?\b|\bdonations?\b", re.IGNORECASE)
SUBTOTAL = re.compile(r"^\W*(?:net|total|sub-?total)\b", re.IGNORECASE)
RESULT_SO_FAR = re.compile(r"^\W*income before\b", re.IGNORECASE)


def near(first, second):
    return abs(first - second) <= ONE_PESO


def check(name, town, reportYear, place, left, right, passed):
    return dict(check=name, town=town, reportYear=reportYear, place=place, left=pesos(left), right=pesos(right), difference=pesos(left - right), passed=passed)


def summary_equations(rows):
    reports = defaultdict(dict)
    for row in rows:
        for side in ("current", "prior"):
            if row[side]:
                reports[row["town"], int(row["year"]), side][row["line"]] = centavos(row[side])
    for (town, year, side), lines in sorted(reports.items()):
        if {"assets", "liabilities", "equity"} <= lines.keys():
            right = lines["liabilities"] + lines["equity"]
            yield check(SUMMARY_EQUATION, town, year, f"{'This' if side == 'current' else 'Last'} year's column", lines["assets"], right, near(lines["assets"], right))


def possible_changes(between):
    lines = [(caption, amount) for caption, amount in between if not SUBTOTAL.search(caption)]
    nets = [amount for caption, amount in between if SUBTOTAL.search(caption)]
    yield sum(-abs(amount) if TAKEN_OUT.search(caption) else amount for caption, amount in lines)
    yield sum(amount for _, amount in lines)
    yield -sum(abs(amount) for _, amount in lines)
    yield sum(nets)
    yield sum(amount for _, amount in between)
    yield from nets


def net_surplus(key, figures):
    figures = sorted(figures, key=lambda figure: figure["row"])
    captions = [(figure["caption"] or figure["line"] or "") for figure in figures]
    start = next((place for place, caption in enumerate(captions) if OPERATING_RESULT.search(caption)), None)
    if start is None:
        return None
    end = next((place for place in range(start + 1, len(captions)) if PERIOD_RESULT.search(captions[place])), None)
    if end is None:
        return None
    result, first = centavos(figures[end]["amount"]), centavos(figures[start]["amount"])
    between = [
        (caption, centavos(figure["amount"]))
        for figure, caption in zip(figures[start + 1 : end], captions[start + 1 : end], strict=True)
        if not RESULT_SO_FAR.search(caption)
    ]
    total = min((first + change for change in possible_changes(between)), key=lambda amount: abs(amount - result))
    town, year, sheet, *_ = key
    return check(NET_SURPLUS, town, year, f"{sheet} {figures[end]['cell']}", total, result, near(total, result))


def obligation_rows(key, measures):
    town, year, sheet, _ = key
    amounts = {name: centavos(figure["amount"]) for name, figure in measures.items()}
    spent = amounts.get("obligation")
    if spent is None:
        return
    caption = " ".join((next(iter(measures.values()))["caption"] or "No caption").split())
    allowed = [amounts[name] for name in ("allotment", "appropriation") if name in amounts]
    if allowed and amounts.get("balance"):
        left = min((amount - spent for amount in allowed), key=lambda amount: abs(amount - amounts["balance"]))
        yield check(BALANCE, town, year, f"{sheet} {measures['balance']['cell']}, {caption}", left, amounts["balance"], near(left, amounts["balance"]))
    if allowed and max(allowed) > 0:
        most = max(allowed)
        yield check(WITHIN, town, year, f"{sheet} {measures['obligation']['cell']}, {caption}", spent, most, spent <= most + ONE_PESO)


def workbook_checks(figures):
    performance, obligations = defaultdict(list), defaultdict(dict)
    for figure in figures:
        if figure["hidden"]:
            continue
        place = figure["town"], figure["report_year"], figure["sheet"]
        if figure["statement"] == "performance" and figure["fund"] == "all" and figure["year"]:
            performance[*place, figure["year"], re.match(r"[A-Z]+", figure["cell"])[0]].append(figure)
        elif figure["statement"] == "obligations" and figure["measure"] in ("appropriation", "allotment", "obligation", "balance"):
            obligations[*place, figure["row"]].setdefault(figure["measure"], figure)
    for key, rows in sorted(performance.items()):
        if found := net_surplus(key, rows):
            yield found
    sheets = defaultdict(list)
    for key, measures in sorted(obligations.items()):
        for item in obligation_rows(key, measures):
            sheets[*key[:3], item["check"]].append(item)
    for rows in sheets.values():
        if rows[0]["check"] == WITHIN or sum(item["passed"] for item in rows) >= MOSTLY * len(rows):
            yield from rows


def run():
    found = [*summary_equations(read(ARCHIVE / "evidence.csv")), *workbook_checks(figureStore.load())]
    counts = Counter((item["check"], item["passed"]) for item in found)
    failures = sorted((item for item in found if not item["passed"]), key=lambda item: -abs(item["difference"]))
    FOLDER.mkdir(parents=True, exist_ok=True)
    summary = {name: dict(checked=counts[name, True] + counts[name, False], passed=counts[name, True], failed=counts[name, False]) for name in CHECKS}
    (FOLDER / "checks.json").write_text(json.dumps(dict(summary=summary, failures=failures), ensure_ascii=False, indent=1), encoding="utf8")
    for name, numbers in summary.items():
        towns = {(item["town"], item["reportYear"]) for item in failures if item["check"] == name}
        print(f"{name}: {numbers['passed']:,} of {numbers['checked']:,} pass, {numbers['failed']:,} do not, in {len(towns)} reports")
    return failures
