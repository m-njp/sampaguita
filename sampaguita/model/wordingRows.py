"""Training lines in other words: phrases of the wording bank, and details named by COA account codes.

Half of a phrase's lines stand where another account belongs, so the model reads the words and not only the
neighbours. A phrase belongs to one fold and only stands on lines of that fold's
towns, so each fold is asked about phrases it never trained on. Phrases of the wording tests are never used.
"""

import json
import random
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

from sampaguita.model.classNames import LABELS, NONE
from sampaguita.model.semanticAugmentation import replace_row_caption
from sampaguita.model.statementWording import SPLITS, WORDING, norm

PLAIN = Path("artifacts/model/multitaskRecipe/rows.jsonl")
TESTS = (Path("reference/wordingTest.json"), Path("reference/wordingTestFinal.json"))
FOLDER = "likely"
ACCOUNT_LINES, OTHER_LINES = 6, 4
WIDEST = 3
FEWEST_TOWNS = 3
DETAILS = {
    "position": ("1-03", "1-04", "1-05", "1-07", "2-01", "2-02", "2-05"),
    "performance": ("4-01", "4-02", "4-04", "5-01", "5-02", "5-05"),
}
HEADINGS = re.compile(
    r"^(?:(?:credit|debit|allotments?|amount|particulars|personal services|personnel services|capital outlay|maintenance and other operating expenses"
    r"|original cost|deduct|intra agency (?:receivables|payables)|other receivables|inventory held for \w+|sheet \d+ of \d+ sheets trial balance \w+ \d{4})\s+)+(?=\S)"
)


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf8").splitlines()]


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf8", newline="\n")


def phrases_of(book):
    """(phrase, account or none, statement or nothing) of a wording file."""
    for label, phrases in book["accounts"].items():
        yield from ((phrase, label, None) for phrase in phrases)
    for role, phrases in book["other_lines"].items():
        yield from ((phrase, NONE, role) for phrase in phrases)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def sealed_phrases():
    """Wordings only used to test. Nothing may learn from them."""
    return {norm(phrase) for path in TESTS if path.exists() for phrase, _, _ in phrases_of(load(path))}


def fits(row, label, role):
    """An account phrase needs a line of that account. Any other phrase needs a line that could have been several accounts."""
    return row["label"] == label and label in row["allowed"] and (role is None or (row["role"] == role and len(row["allowed"]) > WIDEST))


def misplaced(row, label, role):
    """A line of another account where this phrase would also be allowed."""
    return row["label"] not in (label, NONE) and label in row["allowed"] and role in (None, row["role"])


def on_line(phrase, label, host):
    """The phrase on a line of a statement. What it means comes from its words and not from the line it stands on."""
    prompt = replace_row_caption(host["prompt"], phrase)
    return dict(host, id=f"{phrase}|{host['id']}", host=host["id"], phrase=norm(phrase), caption=phrase, label=label, place=host["label"], prompt=prompt)


def details(figures, taken):
    """Names of single accounts, by statement. They have a code of their own, so none of them is a line of totals."""
    towns = defaultdict(set)
    for figure in figures:
        role = next((role for role, groups in DETAILS.items() if figure["code"][:4] in groups), None)
        phrase = HEADINGS.sub("", norm(figure["line"]))
        if role and len(phrase) > WIDEST:
            towns[role, phrase].add(figure["town"])
    return [
        (phrase, NONE, role)
        for (role, phrase), found in sorted(towns.items())
        if len(found) >= FEWEST_TOWNS and not any(phrase in other for other in taken)
    ]


def reworded_rows(phrases, rows, seed=11):
    """Every phrase on a few lines of its own fold, half of them where it belongs and half where it does not."""
    chooser, out = random.Random(seed), []
    byFold = defaultdict(list)
    for row in rows:
        byFold[row["fold"]].append(row)
    for position, (phrase, label, role) in enumerate(phrases):
        count = (ACCOUNT_LINES if label != NONE else OTHER_LINES) // 2
        for belongs in (fits, misplaced):
            hosts = [row for row in byFold[position % SPLITS] if belongs(row, label, role)]
            out += [on_line(phrase, label, host) for host in chooser.sample(hosts, min(count, len(hosts)))]
    return out


def build(outPath, withDetails=False):
    """The rows of the deployed model and the same lines in other words."""
    rows, tests = read_rows(PLAIN), sealed_phrases()
    phrases = [item for item in phrases_of(load(WORDING)) if norm(item[0]) not in tests]
    if withDetails:
        from sampaguita.facts import figureStore

        taken = tests | {norm(phrase) for phrase, _, _ in phrases} | {norm(row["caption"]) for row in rows if row["label"] not in (None, NONE)}
        phrases += details((figure for figure in figureStore.load() if figure["code"]), taken)
    out = reworded_rows(phrases, [row for row in rows if row["label"]])
    write_rows(Path(outPath), rows + out)
    return dict(plain=len(rows), phrases=len(phrases), reworded=len(out))


def separate(root):
    """After training: the printed lines stay in the fold files, and the held-out phrases move to their own file."""
    root = Path(root)
    rows = [row for row in read_rows(root / "trainingRows.jsonl") if row.get("phrase")]
    places = {row["id"]: position for position, row in enumerate(rows)}
    logits = np.full((SPLITS, len(rows), len(LABELS)), np.nan, dtype=np.float32)
    for name in ("oof", "oof_sec"):
        for fold in range(SPLITS):
            path = root / f"{name}{fold}.npz"
            arrays = dict(np.load(path))
            isPhrase = np.array([str(row) in places for row in arrays["ids"]])
            if name == "oof":
                for row, values in zip(arrays["ids"][isPhrase], arrays["logits"][isPhrase], strict=True):
                    logits[fold, places[str(row)]] = values
            np.savez(path, **{key: values[~isPhrase] for key, values in arrays.items()})
    write_rows(root / FOLDER / "rows.jsonl", rows)
    np.savez(root / FOLDER / "scores.npz", ids=np.array([row["id"] for row in rows]), logits=logits)
    write_rows(root / "rows.jsonl", read_rows(PLAIN))
    return len(rows)
