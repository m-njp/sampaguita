import hashlib
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from sampaguita.accounting.workbookPipeline import accepted
from sampaguita.blindValidation.blindFiles import (
    NO_BOOK,
    PAIR,
    blind,
    check_seal,
    extra,
    members,
    saved,
    seal,
    slots,
    write,
)
from sampaguita.blindValidation.expandedGoldAudit import LABEL, YEARS, load, put, verify_answers
from sampaguita.blindValidation.highlightScoring import (
    assess,
    class_counts,
    is_right,
    is_same_row,
    macro,
    pair_of,
    row_of,
)
from sampaguita.core.policy import upper_bound
from sampaguita.model.faceStatementOntology import EXPANDED

DRAWS, BOOT, SEED = 300, 10_000, 20261216
SYSTEMS = dict(first_pass="deterministic", graph="graph", rules="rules")
WIDE = ("first_pass_expanded", "rules_expanded", "graph_expanded")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def draw_audit(planned, review, wide):
    keys = sorted(planned, key=lambda slot: digest("proof4-fresh|" + slot))
    drawn = keys[:DRAWS]
    reviewed = [slot for slot in keys if slot in review][:DRAWS]
    rows = {(slot.split("/")[0], answer["sheet"], row_of(answer["cell"])) for slot, answer in wide.items()}
    return dict(
        draw=drawn,
        reviewed=reviewed,
        replacements=[slot for slot in reviewed if slot not in drawn],
        unavailable=[slot for slot in drawn if slot not in review],
        physical_rows=[list(row) for row in sorted(rows, key=lambda row: digest("proof4-fresh-rows|" + "|".join(row)))[:DRAWS]],
        label=LABEL,
    )


def reread_gold(goldPath):
    check_seal("second")
    gold, planned = load(goldPath), slots()
    put(blind() / "gold_submitted.json", Path(goldPath).read_bytes())
    memberById = {member["id"]: member for member in saved("inventory")}
    results, verified = {}, {}
    for group, wanted in planned.items():
        given = {slot: answer for slot in wanted if (answer := (gold.get(group) or {}).get(slot)) is not None}
        if group == "pdf":
            verified[group] = {slot: answer for slot, answer in given.items() if answer.get("available")}
            found = {slot: "pdf" if slot in verified[group] else "unavailable: " + str(answer.get("reason", "")) for slot, answer in given.items()}
        else:
            found, verified[group] = verify_answers(given, blind(), memberById)
        results |= {f"{group}|{slot}": found.get(slot, "missing from gold") for slot in wanted}
    audit = draw_audit(planned["highlights"], verified["highlights"], verified["expanded"])
    outputs = dict(review=verified["highlights"], expanded_review=verified["expanded"], pdf_review=verified["pdf"], reread=results, audit=audit)
    for name, value in outputs.items():
        write(name, value)
    seal("third", [blind() / f"{name}.json" for name in ("gold_submitted", *outputs)])
    return audit, Counter(result.split(":")[0] for result in results.values())


def share(part, whole, empty=0.0):
    return round(part / whole, 6) if whole else empty


def assess_expanded(pred, gold):
    taken = {slot: answer for slot, answer in pred.items() if accepted(answer)}
    right = [
        slot for slot, answer in taken.items() if slot in gold and is_same_row(answer, gold[slot]) and Decimal(str(answer["value"])) == Decimal(gold[slot]["value"])
    ]
    return dict(
        slots=len(pred),
        available=sum(slot in gold for slot in pred),
        accepted=len(taken),
        correct=len(right),
        wrong=len(taken) - len(right),
        unsupported=sum(slot not in gold for slot in taken),
    )


def assess_drawn_rows(pred, gold, drawn):
    pairs = []
    for slot, answer in gold.items():
        ident, cls, _ = slot.split("/")
        found = pred.get(slot, {})
        if (ident, answer["sheet"], row_of(answer["cell"])) in drawn:
            isFound = accepted(found) and is_same_row(found, dict(sheet=answer["sheet"], cell=answer["cell"]))
            pairs.append((cls, cls if isFound else "abstained or other"))
    counts = [count for count in (class_counts(pairs, cls) for cls in EXPANDED) if count["actual"] + count["returned"]]
    return dict(
        drawn_rows=len(drawn),
        drawn_row_recall=share(sum(actual == found for actual, found in pairs), len(pairs), None),
        drawn_row_macro_f1=share(sum(count["f1"] for count in counts), len(counts)),
    )


def measure_system(pred, gold, pdf, reviewed, planned):
    rows, metrics = assess(pred, gold, pdf, reviewed)
    _, census = assess(pred, gold, pdf, set(gold))
    clean = [slot for slot in reviewed if slot in rows and rows[slot]["accepted"] and not rows[slot]["flags"] and not pred[slot].get("flags")]
    taken = [result for result in rows.values() if result["accepted"]]
    abstained = Counter(answer.get("reason") or answer.get("status", "") for answer in pred.values() if not accepted(answer))
    return rows, metrics | dict(
        planned=planned,
        available=len(gold),
        coverage_correct=share(metrics["correct"], planned),
        coverage_decimal=share(metrics["source_checked"], planned),
        coverage_available=share(metrics["correct"], len(gold)),
        false_accepts=sum(not is_right(result) for result in taken),
        flagged_wrong=sum(result["wrong"] and bool(result["flags"]) for result in taken),
        silent_rate=share(metrics["silent"], metrics["unflagged"], None),
        silent_upper=round(upper_bound(metrics["silent"], metrics["unflagged"]), 6),
        silent_with_system_flags=sum(rows[slot]["wrong"] for slot in clean),
        unflagged_with_system_flags=len(clean),
        abstentions=dict(abstained),
        census=dict(macro=census["audit"]["macro"]) | {name: census[name] for name in ("correct", "wrong", "silent", "unflagged")},
    )


def tally_members(rows, reviewed):
    tally, pairs = defaultdict(Counter), defaultdict(list)
    for name, assessed in rows.items():
        for slot, result in assessed.items():
            ident = slot.split("/")[0]
            tally[ident][f"{name}_correct"] += is_right(result)
            tally[ident][f"{name}_decimal"] += result["accepted"]
            if name == "graph" and slot in reviewed and result["accepted"]:
                tally[ident]["unflagged"] += not result["flags"]
                tally[ident]["silent"] += result["wrong"] and not result["flags"]
                pairs[ident].append(pair_of(slot, result))
    return tally, pairs


def bootstrap(idents, statistic):
    import numpy

    random = numpy.random.default_rng(SEED)
    drawn = ([idents[place] for place in random.integers(0, len(idents), len(idents))] for _ in range(BOOT))
    values = sorted(value for value in map(statistic, drawn) if value is not None)
    return [round(values[int(edge * (len(values) - 1))], 6) for edge in (0.025, 0.975)] if values else None


def intervals_of(idents, tally, pairs):
    def total(pick, name):
        return sum(tally[ident][name] for ident in pick)

    def gain(name):
        return lambda pick: 100 * (total(pick, f"graph_{name}") - total(pick, f"first_pass_{name}")) / (10 * len(pick))

    def row_f1(pick):
        picked = [pair for ident in pick for pair in pairs[ident]]
        return macro(picked)["macro"] if picked else None

    def silent_rate(pick):
        unflagged = total(pick, "unflagged")
        return total(pick, "silent") / unflagged if unflagged else None

    statistics = dict(correct_gain_pp=gain("correct"), decimal_gain_pp=gain("decimal"), macro_f1=row_f1, silent_rate=silent_rate)
    return {name: bootstrap(idents, statistic) for name, statistic in statistics.items()} if idents else {}


def splits_of(pairs, tally, rows):
    def split_by(labelOf):
        groups = defaultdict(list)
        for member in pairs:
            groups[labelOf(member)].append(tally[member["id"]])
        return {
            label: dict(municipalities=len(group), planned=10 * len(group)) | {name: sum(counts[f"{name}_correct"] for counts in group) for name in ("first_pass", "graph")}
            for label, group in groups.items()
        }

    return dict(
        province=split_by(lambda member: member["province"]),
        template=split_by(lambda member: "seen template" if member.get("template_seen") else "new template"),
        year={
            str(year): {name: sum(is_right(result) for slot, result in assessed.items() if slot.endswith(f"/{year}")) for name, assessed in rows.items()}
            for year in YEARS
        },
    )


def score_without_workbook():
    gold, answers = saved("pdf_review"), saved("nobook")
    read = {slot: Decimal(str(answer["value"])) for slot, answer in answers.items() if answer["value"] is not None}
    return dict(
        municipalities=len(members(NO_BOOK)),
        slots=len(answers),
        read=len(read),
        gold_available=len(gold),
        correct=sum(slot in gold and value == Decimal(str(gold[slot]["value"])) for slot, value in read.items()),
    )


def gates_of(idents, provinces, reviewed, gain, graph):
    def gate(value, required, isPassed, **more):
        return dict(value=value, required=required, passed=isPassed) | more

    score, silent = graph["audit"]["macro"], graph["silent_rate"]
    gates = dict(
        fresh_pairs=gate(len(idents), ">= 30", len(idents) >= 30),
        provinces=gate(len(provinces), ">= 3", len(provinces) >= 3),
        audited=gate(len(reviewed), ">= 300", len(reviewed) >= 300),
        coverage=gate(gain, "correct and Decimal gain >= +15 pp", min(gain["correct_pp"], gain["decimal_pp"]) >= 15),
        macro_f1=gate(score, ">= 0.85 (graph engine, non-abstained audited)", score >= 0.85),
        silent=gate(silent, "< 1.0%", silent is not None and silent < 0.01, upper=graph["silent_upper"]),
    )
    return dict(note="extra panel: secondary benchmark, never gated; reference only", reference=gates) if extra() else gates


def score():
    for name in ("lock", "first", "second", "third"):
        check_seal(name)
    pairs = members(PAIR)
    idents = [member["id"] for member in pairs]
    planned = 10 * len(idents)

    def keep(name):
        return {slot: answer for slot, answer in saved(name).items() if slot.split("/")[0] in idents}

    gold, wideGold, audit = keep("review"), keep("expanded_review"), saved("audit")
    reviewed = set(audit["reviewed"])
    pdf = {(row["town"], row["line"]): row for row in saved("pdf")}
    preds = {name: keep(file) for name, file in SYSTEMS.items()}
    measured = {name: measure_system(pred, gold, pdf, reviewed, planned) for name, pred in preds.items()}
    rows, systems = ({name: pair[place] for name, pair in measured.items()} for place in (0, 1))
    first, graph = systems["first_pass"], systems["graph"]
    gained, read = (graph[name] - first[name] for name in ("correct", "source_checked"))
    gain = dict(
        correct_pp=round(100 * gained / planned, 4) if planned else 0.0,
        decimal_pp=round(100 * read / planned, 4) if planned else 0.0,
        headroom_recovery=round(gained / max(1, len(gold) - first["correct"]), 6),
    )
    tally, auditPairs = tally_members(rows, reviewed)
    drawn = {tuple(row) for row in audit["physical_rows"]}
    provinces = sorted({member["province"] for member in pairs})
    metrics = dict(
        systems=systems,
        gain=gain,
        intervals=intervals_of(idents, tally, auditPairs),
        splits=splits_of(pairs, tally, rows),
        expanded={name: assess_expanded(keep(name), wideGold) | assess_drawn_rows(keep(name), wideGold, drawn) for name in WIDE},
        no_workbook=score_without_workbook(),
        gates=gates_of(idents, provinces, reviewed, gain, graph),
        provinces=provinces,
        municipalities=len(idents),
        label=LABEL,
        bootstrap=dict(B=BOOT, seed=SEED),
    )
    write("metrics", metrics)
    write("taxonomy", {name: taxonomy(rows[name], pred, gold, saved("reread")) for name, pred in preds.items()})
    return metrics


def taxonomy(rows, pred, gold, reread):
    counts, wrong = Counter(), []
    for slot, result in sorted(rows.items()):
        answer = pred[slot]
        if slot not in gold:
            counts["unavailable: " + reread.get(f"highlights|{slot}", "not in gold")] += 1
        elif not result["accepted"]:
            counts["abstained: " + str(answer.get("reason") or answer.get("status", ""))] += 1
        elif is_right(result):
            counts["correct"] += 1
        else:
            counts["wrong value or row"] += 1
            about = dict(slot=slot, cell=answer.get("cell"), caption=answer.get("labels"), value=answer.get("value"), flags=result["flags"])
            tier = answer.get("evidence") or answer.get("tier") or "first_pass"
            wrong.append(about | dict(gold_cell=gold[slot]["cell"], gold_value=gold[slot]["value"], tier=tier))
    return dict(counts=dict(counts), wrong=wrong)
