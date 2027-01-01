"""The gates for the statement reader: the same held-out challenges put to it and to the deployed model.

Every challenge line sits inside its real statement, and each model answers with the fold that never saw that town.
Lines from other countries' statements were seen by no fold, so all five vote.
"""

import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from sampaguita.model import mondrianConformal
from sampaguita.model.classNames import NONE
from sampaguita.model.pageFiles import read_pages
from sampaguita.model.readerDecisions import ROOT, Trust, accepted, calibration_rows, learned
from sampaguita.model.semanticAugmentation import extract_row_caption, replace_row_caption
from sampaguita.model.statementWording import norm

DEPLOYED = Path("artifacts/model/multitaskRecipe")
FOLDER = ROOT / "challenges"
WORDING_TEST = Path("reference/wordingTest.json")
OUTSIDE = {"outside": Path("reference/outsideStatements.json"), "outside_final": Path("reference/outsideStatementsFinal.json")}
MAGNITUDES = Path("reference/outsideMagnitudes.json")
RECORDED = ("perturb", "ood", "unseen", "split_adversarial")
OUT = Path("results/statementReader/gates.json")
PER_PHRASE = 8
QUESTION = "Which face-statement line is this row?"
TITLES = {"position": "statement of financial position", "performance": "statement of financial performance"}


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf8").splitlines()]


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf8", newline="\n")


def torn_text(prompt, side, place):
    """The neighbouring line without an amount, which may be half of a caption torn over two rows."""
    found = next((line for line in prompt.split("\n") if line.startswith(side + ": ")), "")
    part = found[len(side) + 2 :].split(" | ")[place]
    return part.removesuffix(" [text-only]") if part.endswith(" [text-only]") else None


def challenge_page(row, page):
    """The challenge line in its own statement, with a torn half beside it when the challenge has one."""
    lines, known = [], {norm(line["caption"]) for line in page["lines"]}
    for line in page["lines"]:
        if line["id"] != row["host"]:
            lines.append(line)
            continue
        halves = [torn_text(row["prompt"], "Above", -1), torn_text(row["prompt"], "Below", 0)]
        before, after = (
            [dict(line, id=f"{row['id']}|{place}", caption=half, amount=False, level="heading", allowed=None, label=None)]
            if half and norm(half) not in known
            else []
            for place, half in enumerate(halves)
        )
        lines += [*before, dict(line, id=row["id"], caption=extract_row_caption(row["prompt"])), *after]
    return dict(page, id=row["id"], lines=lines)


def wording_rows(rows):
    """Test phrases put on held-out lines of every fold: one line, the whole sheet, and lines to be refused."""
    test, chooser = json.loads(WORDING_TEST.read_text(encoding="utf8")), random.Random(5)
    out = []

    def add(kind, phrase, sources):
        for source in chooser.sample(sources, min(PER_PHRASE, len(sources))):
            out.append(
                dict(
                    source,
                    id=f"{kind}|{phrase}|{source['id']}",
                    host=source["id"],
                    kind=kind,
                    phrase=phrase,
                    expect=source["label"],
                    prompt=replace_row_caption(source["prompt"], phrase),
                )
            )

    for label, phrases in test["accounts"].items():
        for phrase in phrases:
            add("one line reworded", phrase, [row for row in rows if row["label"] == label])
    for role, phrases in test["other_lines"].items():
        for phrase in phrases:
            add("unrelated line", phrase, [row for row in rows if row["label"] == NONE and row["role"] == role and len(row["allowed"]) > 3])
    return out


def outside_rows(statements):
    """Row prompts for the deployed model, in the form it was trained on, with each line's relative size."""
    out, sizes = [], json.loads(MAGNITUDES.read_text(encoding="utf8"))
    for page in statements:
        lines = page["lines"]
        for position, line in enumerate(lines):
            if not line["amount"]:
                continue

            def tagged(part):
                return " | ".join(f"{other['caption']} [{'amount' if other['amount'] else 'text-only'}]" for other in part)

            prompt = "\n".join(
                [
                    f"Statement: {TITLES[page['role']]}",
                    f"Section: {line['section'] or 'unknown'}",
                    f"Level: {line['level']}",
                    f"Magnitude: {sizes[line['id']]}",
                    f"Above: {tagged(lines[max(0, position - 2) : position]) or '(start of statement)'}",
                    f"Row: {line['caption']}",
                    f"Below: {tagged(lines[position + 1 : position + 3]) or '(end of statement)'}",
                    QUESTION,
                ]
            )
            kind = "outside account" if line["label"] not in (None, NONE) else "outside unrelated line" if line["label"] else "either way"
            out.append(
                dict(
                    id=line["id"], host=line["id"], kind=kind, expect=line["label"], label=line["label"], allowed=line["allowed"],
                    role=page["role"], group=page["group"], fold=None, prompt=prompt,
                )
            )  # fmt: skip
    return out


def build():
    """run.py reader-challenges --build: pages for the reader and rows for the deployed model."""
    pages = read_pages()
    host = {line["id"]: page for page in pages for line in page["lines"]}
    counts = {}
    for name in RECORDED:
        rows = [
            dict(row, id=f"{row['id']}|{row['host']}", recorded=row["id"])
            for row in read_rows(DEPLOYED / "challenges" / f"{name}.jsonl")
            if row["host"] in host
        ]
        write_rows(FOLDER / f"{name}.jsonl", rows)
        write_rows(FOLDER / f"{name}Pages.jsonl", [challenge_page(row, host[row["host"]]) for row in rows])
        counts[name] = len(rows)
    rows = wording_rows([row for row in read_rows(DEPLOYED / "rows.jsonl") if row["label"] and row["id"] in host])
    write_rows(FOLDER / "wording.jsonl", rows)
    write_rows(FOLDER / "wordingPages.jsonl", [challenge_page(row, host[row["host"]]) for row in rows])
    counts["wording"] = len(rows)
    for name, path in OUTSIDE.items():
        statements = json.loads(path.read_text(encoding="utf8"))
        rows = outside_rows(statements)
        write_rows(FOLDER / f"{name}.jsonl", rows)
        write_rows(FOLDER / f"{name}Pages.jsonl", statements)
        counts[name] = len(rows)
    return counts


def own_scores(rows, scores):
    """Each row's scores from the fold that never saw its town, or every fold's when no fold did.
    Lines that share an id are told apart by their order, and a missing score stops the run."""
    places, seen = defaultdict(list), Counter()
    for position, name in enumerate(scores["ids"]):
        places[str(name)].append(position)
    chosen = []
    for row in rows:
        chosen.append(places[row["id"]][seen[row["id"]]])
        seen[row["id"]] += 1
    picked = np.asarray(scores["logits"], dtype=float)[:, chosen]
    if rows[0]["fold"] is None:
        return picked
    own = picked[[row["fold"] for row in rows], np.arange(len(rows))]
    if np.isnan(own).any():
        raise ValueError(f"{int(np.isnan(own).any(1).sum())} lines have no score from the fold that never saw their town")
    return own


def tally(rows, answers):
    out = defaultdict(Counter)
    for row, answer in zip(rows, answers, strict=True):
        expect = row["expect"] if row["expect"] not in (None, NONE) else None
        count = out[row.get("variant") or row.get("kind") or "all"]
        count["lines"] += 1
        given = answer if answer != NONE else None
        count["accepted right"] += bool(given and given == expect)
        count["accepted wrong"] += bool(given and given != expect)
        count["account called none"] += bool(answer == NONE and expect)
    return {kind: dict(count) for kind, count in sorted(out.items())}


def deployed_answers(name, rows):
    recorded = DEPLOYED / "challenges" / f"{name}.npz"
    rows = [dict(row, id=row.get("recorded", row["id"])) for row in rows]
    return classifier_answers(rows, np.load(recorded if recorded.exists() else FOLDER / f"{name}Deployed.npz"), DEPLOYED)


def classifier_answers(rows, scores, root):
    """What a trained set of folds may accept, by its own calibration; None where it must stay silent."""
    from sampaguita.model import freshDecisions

    logits = own_scores(rows, scores)
    calibration, limits, temperatures, _, words = freshDecisions.calibration(root)
    mask = mondrianConformal.allowed_mask(rows)
    if rows[0]["fold"] is None:
        chosen, _ = freshDecisions.decide(rows, dict(scores), root=root)
        return [None if chosen[row["id"]]["ood"] else chosen[row["id"]]["cls"] for row in rows]
    probs = mondrianConformal.softmax(logits / np.array([[temperatures[row["fold"]]] for row in rows]), mask)
    energy = mondrianConformal.energy(logits, mask)
    chosen = mondrianConformal.sets(rows, probs, calibration)
    return [
        None
        if energy[position] > limits[row["fold"]]
        or mondrianConformal.lexical_novelty(row["prompt"], words[row["fold"]]) >= mondrianConformal.LEXICAL_OOD
        else chosen[position]["cls"]
        for position, row in enumerate(rows)
    ]


def audited(decisions, eligible):
    """A model's decisions inside the real extraction, scored on the sealed answer key and on every highlight."""
    from sampaguita.blindValidation.expandedGoldAudit import check_seal
    from sampaguita.blindValidation.highlightScoring import assess, sample
    from sampaguita.model import developmentRun

    check_seal()
    inventory, books, base = developmentRun.panel()
    predicted, wide, _, _ = developmentRun.run_arm("v25p", inventory, books, base, decisions, tuple(eligible))
    gold = developmentRun.load(developmentRun.PANEL / "review.json")
    printed = {(row["town"], row["line"]): row for row in developmentRun.load(developmentRun.PANEL / "pdf.json")}
    key = developmentRun.load(developmentRun.OUT / "expanded_gold.json")
    slots = developmentRun.load(developmentRun.OUT / "auditPackage" / "slots.json")["slots"]["expanded"]
    metrics, census = (assess(predicted, gold, printed, chosen)[1] for chosen in (set(sample(gold)), set(gold)))
    return dict(
        highlights=developmentRun._brief(metrics, census),
        answer_key=developmentRun.score_expanded(wide, key, slots)["counts"],
        filled=developmentRun.fills(wide),
        eligible=list(eligible),
        same_as_recorded={
            name: sum(new.get(slot, {}).get("cell") != old.get("cell") for slot, old in recorded.items())
            for name, new, recorded in (
                ("highlights changed", predicted, developmentRun.load(developmentRun.OUT / "predictions" / "v25p.json")),
                ("expanded changed", wide, developmentRun.load(developmentRun.OUT / "predictions" / "v25p_expanded.json")),
            )
        },
    )


def compare():
    """run.py reader-challenges: both models on every challenge, and whether the reader may replace the deployed one."""
    rows, logits = calibration_rows()
    trust = Trust().fit(rows, logits)
    printed = [position for position, row in enumerate(rows) if row["printed"]]
    held = [dict(rows[position], expect=rows[position]["label"], kind="as printed") for position in printed]
    result = dict(
        bar=trust.bar,
        phrases=len({row["phrase"] for row in rows}),
        challenges={"printed": dict(reader=tally(held, [accepted(item) for item in trust.decide(held, logits[printed], [row["fold"] for row in held])]))},
    )
    for name in (*RECORDED, "wording", *OUTSIDE):
        challenge = read_rows(FOLDER / f"{name}.jsonl")
        folds = None if challenge[0]["fold"] is None else [row["fold"] for row in challenge]
        scores = own_scores(challenge, np.load(FOLDER / f"{name}.npz"))
        answers = [accepted(item) for item in trust.decide(challenge, scores, folds)]
        result["challenges"][name] = dict(reader=tally(challenge, answers), deployed=tally(challenge, deployed_answers(name, challenge)))
        result["challenges"][name]["reader_wrong"] = [
            dict(caption=extract_row_caption(row["prompt"]), expect=row["expect"], answer=answer)
            for row, answer in zip(challenge, answers, strict=True)
            if answer not in (None, NONE) and answer != row["expect"]
        ]
    decisions, risk = learned(read_rows(DEPLOYED / "rows.jsonl"), trust)
    result["audited"] = audited(decisions, risk["eligible"])
    result["gates"] = gates(result["challenges"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    return result


def total(counts, field):
    return sum(count.get(field, 0) for count in counts.values())


def gates(challenges):
    """The reader may take over only when no challenge has more wrong acceptances and new wording is accepted more often."""
    both = {name: item for name, item in challenges.items() if "deployed" in item and name != "outside"}
    wording = challenges["wording"]
    return dict(
        no_more_wrong_acceptances={name: total(item["reader"], "accepted wrong") <= total(item["deployed"], "accepted wrong") for name, item in both.items()},
        printed_lines_without_error=total(challenges["printed"]["reader"], "accepted wrong") <= 1,
        accepts_more_new_wording=total(wording["reader"], "accepted right") > total(wording["deployed"], "accepted right"),
    )
