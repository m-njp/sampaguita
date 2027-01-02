import json
import random
import re
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations, product

from sampaguita.core.policy import load_policy
from sampaguita.core.shared import ARCHIVE, RESULTS, read
from sampaguita.facts import figureStore

FOLDER = RESULTS / "summaryGaps"
GAPS = FOLDER / "gaps.json"
CHANCE = FOLDER / "chance.json"
STATEMENT = {"assets": "position", "liabilities": "position", "equity": "position", "revenue": "performance", "expenses": "performance"}
SMALLEST_TERM = 100_000
SMALLEST_GAP = int(load_policy().tolerances["equationPesos"] * 100)
TRIES = 10
SEED = 20270101
BIG_GAP = 100_000_000
SMALL_SLIP = 1_000
MOST_BELOW = 14
RESULT_LINE = re.compile(r"surplus|deficit|income from operations|operating income", re.IGNORECASE)
ONE_TERM = "One missing term"
TWO_TERMS = "Two missing terms"
THREE_TERMS = "Three missing terms"
ONE_FUND = "Missing term of a single fund"
NEAR_TERM = "Missing term with a small slip"
EARLIER = "Taken from the report before"
ELSEWHERE = "Another line or column"
LATER = "Restated in the next report"
CORRECTED = "Changed in the next summary"
OPEN = "Unexplained"
SAME_FIGURE = ("town", "year", "line", "summary", "workbook")
ANSWERS = (ONE_TERM, TWO_TERMS, THREE_TERMS, ONE_FUND, NEAR_TERM, ELSEWHERE, EARLIER, LATER)


def centavos(amount):
    return round(Decimal(str(amount)) * 100)


def pesos(amount):
    return float(Decimal(amount) / 100)


def read_gaps():
    gaps, rows = [], read(ARCHIVE / "evidence.csv")
    reprinted = {(row["town"], int(row["year"]) - 1, row["line"]): centavos(row["prior"]) for row in rows if row["prior"]}
    for row in rows:
        for side, age in (("current", 0), ("prior", 1)):
            difference = row[f"{side}_pdf_minus_book"]
            if difference and abs(centavos(difference)) > SMALLEST_GAP:
                gaps.append(
                    dict(
                        town=row["town"],
                        reportYear=int(row["year"]),
                        year=int(row["year"]) - age,
                        line=row["line"],
                        side=side,
                        summary=centavos(row[side]),
                        workbook=centavos(row[f"book_{side}"]),
                        workbookPlace=f"{row['sheet']} {row[f'{side}_cell']}",
                        summaryPlace=f"Page {row['page']}",
                        file=row["file"],
                        nextSummary=reprinted.get((row["town"], int(row["year"]), row["line"])) if side == "current" else None,
                    )
                )
    return gaps


def reports_of(figures, wanted):
    reports = defaultdict(list)
    for figure in figures:
        key = figure["town"], figure["report_year"]
        if key in wanted and not figure["hidden"]:
            amount = abs(centavos(figure["amount"]))
            if amount >= SMALLEST_TERM:
                reports[key].append(
                    dict(
                        amount=amount,
                        signed=centavos(figure["amount"]),
                        caption=" ".join((figure["caption"] or figure["line"] or "No caption").split()),
                        sheet=figure["sheet"],
                        cell=figure["cell"],
                        row=figure["row"],
                        statement=figure["statement"],
                        fund=figure["fund"],
                        year=figure["year"],
                        measure=figure["measure"],
                    )
                )
    return reports


def by_amount(figures):
    amounts = defaultdict(list)
    for figure in figures:
        amounts[figure["amount"]].append(figure)
    return amounts


def same_statement(figures, gap):
    sheet = gap["workbookPlace"].rsplit(" ", 1)[0].strip()
    return [
        figure
        for figure in figures
        if figure["year"] == gap["year"] and (figure["statement"] == STATEMENT[gap["line"]] or figure["sheet"].strip() == sheet)
    ]


def below_result(figures):
    first = {}
    for figure in figures:
        if RESULT_LINE.search(figure["caption"]):
            first[figure["sheet"]] = min(figure["row"], first.get(figure["sheet"], figure["row"]))
    return [figure for figure in figures if figure["row"] > first.get(figure["sheet"], float("inf"))]


def term(figure, sign):
    return dict(caption=figure["caption"], place=f"{figure['sheet']} {figure['cell']}", amount=pesos(figure["amount"]), sign=sign)


def one_term(amounts, difference):
    found = amounts.get(abs(difference))
    return [term(found[0], 1 if difference > 0 else -1)] if found else None


def two_terms(amounts, difference, closed, second=None):
    found = []
    for first, holders in amounts.items():
        if first in closed:
            continue
        for sign in (1, -1):
            rest = difference - sign * first
            if rest == 0 or abs(rest) in closed or abs(rest) == first or (second is None and abs(rest) > first):
                continue
            others = (amounts if second is None else second).get(abs(rest))
            if others:
                distance = min(abs(one["row"] - other["row"]) if one["sheet"] == other["sheet"] else 10_000 for one in holders for other in others)
                found.append((distance, [term(holders[0], sign), term(others[0], 1 if rest > 0 else -1)]))
    return min(found, key=lambda item: item[0])[1] if found else None


def three_terms(amounts, difference):
    for chosen in combinations(sorted(amounts)[-MOST_BELOW:], 3):
        for signs in product((1, -1), repeat=3):
            if sum(sign * amount for sign, amount in zip(signs, chosen, strict=True)) == difference:
                return [term(amounts[amount][0], sign) for sign, amount in zip(signs, chosen, strict=True)]
    return None


def near_term(amounts, difference):
    for amount, holders in amounts.items():
        note = typing_slip(abs(difference), amount)
        if abs(abs(difference) - amount) <= SMALL_SLIP or (note and "swapped" in note):
            return [term(holders[0], 1 if difference > 0 else -1)]
    return None


def typing_slip(summary, workbook):
    first, second = str(abs(summary)), str(abs(workbook))
    if len(first) < 8 or len(second) < 8:
        return None
    if len(first) == len(second):
        places = [place for place in range(len(first)) if first[place] != second[place]]
        if len(places) == 1:
            return "One digit differs."
        if len(places) == 2 and places[1] == places[0] + 1 and first[places[0]] == second[places[1]] and first[places[1]] == second[places[0]]:
            return "Two neighbouring digits are swapped."
    longer, shorter = (first, second) if len(first) > len(second) else (second, first)
    if len(longer) == len(shorter) + 1 and any(longer[:place] + longer[place + 1 :] == shorter for place in range(len(longer))):
        return "One digit is missing."
    return None


def explain(gap, views):
    summary, workbook = gap["summary"], gap["workbook"]
    difference = summary - workbook
    closed = {abs(summary), abs(workbook)}
    statement = views["statement"]
    if terms := one_term(statement, difference):
        return ONE_TERM, terms, ""
    if found := views["here"].get(abs(summary)):
        figure = found[0]
        return ELSEWHERE, [], f"The summary's amount stands at {figure['sheet']} {figure['cell']}, {figure['caption']}, {figure['year'] or 'year not stated'}, fund: {figure['fund']}."
    for name, step in ((LATER, 1), (EARLIER, -1)):
        if found := views[name].get(abs(summary)):
            figure = found[0]
            return name, [], f"The same amount stands in the {gap['reportYear'] + step} workbook at {figure['sheet']} {figure['cell']}, {figure['caption']}."
    searches = (
        (TWO_TERMS, lambda: two_terms(statement, difference, closed)),
        (THREE_TERMS, lambda: three_terms(views["below"], difference)),
        (ONE_FUND, lambda: one_term(views["funds"], difference) or two_terms(views["below"], difference, closed, views["funds"])),
        (NEAR_TERM, lambda: near_term(views["below"], difference)),
    )
    for name, search in searches:
        if terms := search():
            return name, terms, ""
    slip = typing_slip(summary, workbook)
    return OPEN, [], f"{slip} This is only a hint, because luck finds as many." if slip else ""


def corrected(gap, statement):
    later = gap["nextSummary"]
    if later is None or later == gap["summary"]:
        return None
    if later == gap["workbook"]:
        return "The next summary prints the workbook's amount instead."
    if terms := one_term(statement, later - gap["workbook"]):
        return f"The next summary prints the workbook's amount with {terms[0]['caption']} counted in."
    return None


def share_answers(results):
    known = {}
    for item in results:
        if item["answer"] != OPEN:
            known.setdefault(tuple(item[name] for name in SAME_FIGURE), item)
    for item in results:
        other = known.get(tuple(item[name] for name in SAME_FIGURE))
        if item["answer"] == OPEN and other:
            item |= dict(answer=other["answer"], terms=other["terms"], left=other["left"], note=f"Found in the {other['reportYear']} workbook, where the same figure stands.")


def views_of(reports, gap):
    here, later, earlier = (reports.get((gap["town"], gap["reportYear"] + step), []) for step in (0, 1, -1))
    funds = same_statement(here, gap)
    statement = [figure for figure in funds if figure["fund"] == "all"]
    return {
        "here": by_amount(here),
        "statement": by_amount(statement),
        "below": by_amount(below_result(statement)),
        "funds": by_amount(funds),
        LATER: by_amount(later),
        EARLIER: by_amount(earlier),
    }


def by_chance(gaps, prepared):
    chooser = random.Random(SEED)
    counts, tried = Counter(), 0
    for gap, views in zip(gaps, prepared, strict=True):
        strangers = [other for other in gaps if other["town"] != gap["town"]]
        for other in chooser.sample(strangers, min(TRIES, len(strangers))):
            wrong = gap | dict(summary=gap["workbook"] + other["summary"] - other["workbook"])
            answer = explain(wrong, views)[0]
            counts[answer] += 1
            tried += 1
    return counts, tried


def measured(gaps, prepared, answers):
    counts = Counter(answers)
    lucky, tried = by_chance(gaps, prepared)
    return dict(
        gaps=len(gaps),
        wrong_gaps=tried,
        answers={
            answer: dict(
                found=counts[answer],
                share=round(counts[answer] / len(gaps), 4),
                by_chance=None if answer == CORRECTED else round(lucky[answer] / max(1, tried), 4),
            )
            for answer in (*ANSWERS, CORRECTED, OPEN)
        },
    )


def run():
    gaps = read_gaps()
    wanted = {(gap["town"], gap["reportYear"] + later) for gap in gaps for later in (-1, 0, 1)}
    print(f"{len(gaps)} gaps in {len({(gap['town'], gap['reportYear']) for gap in gaps})} reports", flush=True)
    reports = reports_of(figureStore.load(), wanted)
    print("Figures loaded", flush=True)
    prepared = [views_of(reports, gap) for gap in gaps]
    results = []
    for gap, views in zip(gaps, prepared, strict=True):
        answer, terms, note = explain(gap, views)
        if answer == OPEN and (change := corrected(gap, views["statement"])):
            answer, note = CORRECTED, change
        found = sum(round(item["amount"] * 100) * item["sign"] for item in terms)
        results.append(
            gap
            | dict(
                summary=pesos(gap["summary"]),
                workbook=pesos(gap["workbook"]),
                gap=pesos(gap["summary"] - gap["workbook"]),
                left=pesos(gap["summary"] - gap["workbook"] - found),
                answer=answer,
                terms=terms,
                note=note,
                nextSummary=None if gap["nextSummary"] is None else pesos(gap["nextSummary"]),
            )
        )
    print("Testing wrong gaps, to see what luck alone finds", flush=True)
    share_answers(results)
    answers = [item["answer"] for item in results]
    chance = {}
    for name, isBig in (("one million pesos or more", True), ("less than one million pesos", False)):
        chosen = [place for place, gap in enumerate(gaps) if (abs(gap["summary"] - gap["workbook"]) >= BIG_GAP) == isBig]
        chance[name] = measured([gaps[place] for place in chosen], [prepared[place] for place in chosen], [answers[place] for place in chosen])
    results.sort(key=lambda item: -abs(item["gap"]))
    FOLDER.mkdir(parents=True, exist_ok=True)
    GAPS.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf8")
    CHANCE.write_text(json.dumps(chance, indent=1), encoding="utf8")
    for name, part in chance.items():
        print(f"Gaps of {name}: {part['gaps']}, wrong gaps tried: {part['wrong_gaps']}")
        for answer, numbers in part["answers"].items():
            luck = "not tested" if numbers["by_chance"] is None else f"{numbers['by_chance']:.1%}"
            print(f"  {answer:32} {numbers['found']:4} gaps, {numbers['share']:.1%}, by luck {luck}")
    return results
