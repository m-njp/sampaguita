"""The Sampaguita 2.5P study pages in results/dashboard (offline)."""

import json
from html import escape as escapeHtml
from pathlib import Path

from sampaguita.core.shared import RESULTS
from sampaguita.reports.builders.findingWording import (
    check_sentence,
    check_title,
    describe_anomaly,
)

OUT = RESULTS / "dashboard"
DEV = OUT / "development"
PAGES = (
    ("Extraction.html", "Extraction Results", "M3 4h18v16H3zM3 9h18m-9 0v11M3 14h18"),
    ("Proofs.html", "Model Proofs", "M3 4v16h18M7 15l4-5 3 3 6-8"),
    ("Explanations.html", "Audit Explanations", "M6 3h8l5 5v13H5V3zM14 3v6h5M9 13h6m-6 4h4"),
)


def load(path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else None


def table(head, rows, classes=None):
    out = ["<div><table><thead><tr>", *(f"<th>{header}</th>" for header in head), "</tr></thead><tbody>"]
    for position, row in enumerate(rows):
        cls = f' class="{classes[position]}"' if classes and classes[position] else ""
        out.append(f"<tr{cls}>" + "".join(f"<td>{value}</td>" for value in row) + "</tr>")
    return "".join(out) + "</tbody></table></div>"


def pending(what):
    return f"<p>{escapeHtml(what)}</p>"


VERDICT_MARKS = {
    "correct": "✓",
    "correct abstention": "✓ abstained",
    "silent (abstained, value available)": "silent",
}


def region_one_names():
    inventory = load(RESULTS / "regionOnePanel" / "inventory.json") or []
    return {str(entry["id"]): f"{entry['town']} ({entry['province']})" for entry in inventory}


def explanations():
    explanations = load(DEV / "explanations.json")
    if not explanations:
        return pending("Explanations are written after generation and grounding.")
    items = []
    for record in explanations["records"]:
        matched = [link for link in record["links"] if link["matched"]]
        quotes = "".join(
            f"<li>p. {link['page']}: <q>{escapeHtml(link['quote'])}</q></li>" for link in matched
        )
        pages = sorted({link["page"] for link in record["links"]} | set(record.get("pages") or []))
        if record["kind"] == "anomaly":
            title, sentence = describe_anomaly(record)
        else:
            sentence = check_sentence(record["discrepancy"])
            title = check_title(record["kind"], sentence)
        citation = f"{len(matched)} cited" if matched else "not cited"
        items.append(
            f'<details data-tags="{"linked" if matched else "none"} {escapeHtml(record["kind"])}"><summary><b>{escapeHtml(record["town"])} '
            f"{record['year']}</b> {escapeHtml(title)} <small>{citation}</small></summary>"
            f"<p>{escapeHtml(sentence)}</p>"
            + (f"<ul>{quotes}</ul>" if quotes else "")
            + (
                f"<p><small>Summary pages checked: {', '.join(str(page) for page in pages)}</small></p>"
                if pages
                else ""
            )
            + "</details>"
        )
    statistics = explanations["stats"]
    citedCount = sum(
        any(link["matched"] for link in record["links"]) for record in explanations["records"]
    )
    return "".join(
        [
            f"<p>COA Executive Summary passages for each workbook check. A quote counts as a citation only when it "
            f"appears word for word on the page and prints the same amount. {citedCount} of {len(explanations['records'])} "
            f"checks are cited; {statistics.get('claims dropped', 0)} claims were dropped.</p>",
            '<div class="filters" data-unit="check"><input type="search" placeholder="Municipality, year or check" '
            'aria-label="Search checks"><select aria-label="Citations"><option value="">All Checks</option>'
            '<option value="linked">Cited by COA</option></select><output aria-live="polite"></output></div>',
            *items,
        ]
    )


CAVEATS = (
    "These results come from the statements Sampaguita was built on. Its accuracy on other regions is not known.",
    "The answer key was reviewed by AI and still needs an independent check.",
    "Explanations are advisory. Every published quote and amount is checked against the cited page.",
)


def extraction():
    ladder = load(DEV / "ladder.json")
    if not ladder or "v25p" not in ladder:
        return pending("The development run has not been written yet.")
    current = ladder["v25p"]
    places = region_one_names()
    highlights, filled, audit = current["highlights"], current["expanded"], current["expanded_audit"]
    openSlots = []
    for slotKey, slot in sorted(audit["rows"].items(), key=lambda entry: (places.get(entry[0].split("/")[0], entry[0]), entry[0])):
        if not slot["verdict"].startswith("correct"):
            ident, accountClass, year = slotKey.split("/")
            openSlots.append(
                [
                    escapeHtml(places.get(ident, ident)),
                    year,
                    escapeHtml(accountClass.replace("_", " ")),
                    escapeHtml(VERDICT_MARKS.get(slot["verdict"], slot["verdict"])),
                ]
            )
    parts = [
        "<h2>Region I Highlights</h2>",
        table(
            ["Correct", "Wrong", "Silent", "Source-Checked"],
            [[highlights["correct"], highlights["wrong"], highlights["silent"], highlights["source_checked"]]],
        ),
        "<h2>Evidence Tiers</h2>",
        table(
            ["Tier", "Slots", "Meaning"],
            [
                [
                    "Proven (Exact Math)",
                    filled["by_evidence"].get("Proven (Exact Math)", 0),
                    "An exact Decimal identity holds; the cell re-reads to the cent.",
                ],
                [
                    "Exact Math, Scope Not Stated",
                    filled["by_evidence"].get("Exact Math, Scope Not Stated", 0),
                    "The identity holds, but the sheet does not say whether it covers all funds.",
                ],
                [
                    "High-Confidence Semantic (Decimal Cell Verified)",
                    filled["by_evidence"].get("High-Confidence Semantic (Decimal Cell Verified)", 0),
                    "A verified alias, pattern or model answer; the cell re-reads to the cent.",
                ],
            ],
        ),
        "<h2>Fills by Account Class</h2>",
        table(
            ["Class", "Slots Filled"],
            [
                *([escapeHtml(name.replace("_", " ")), count] for name, count in sorted(filled["by_class"].items())),
                ["<b>All 22 classes</b>", f"<b>{filled['total']:,}</b>"],
            ],
        ),
        "<h2>Audited Slots</h2>",
        table(
            ["Verdict", "Slots"],
            [[escapeHtml(verdict), count] for verdict, count in sorted(audit["counts"].items())],
        ),
    ]
    if openSlots:
        parts += [
            f"<p>{len(openSlots)} of {len(audit['rows'])} audited slots were not correct:</p>",
            table(["Municipality", "FY", "Account", "Result"], openSlots),
        ]
    return "".join(parts)


def proofs():
    learned = load(DEV / "learned_v25p.json")
    checks = load(DEV / "gates_learning.json")
    training = load(DEV / "training_multitaskRecipe.json")
    if not learned or not checks:
        return pending("Model proofs are written after the development run.")
    unseen = checks["G5_zero_overlap"]["v25p"]
    scores = [
        [name, f"{score['macro_f1']:.4f}", score["n"], score["answered"], score["wrong"]]
        for name, score in (
            ("Financial position rows", learned["learning"]["position"]["new_labels"]),
            ("Financial performance rows", learned["learning"]["performance"]["new_labels"]),
            ("Captions never seen in training", unseen),
        )
    ]
    raw, scaled = checks["calibration"]["raw"], checks["calibration"]["scaled"]
    stress = [
        [
            "Account head calibration (NLL / Brier / ECE)",
            f"before scaling {raw['nll']:.4f} / {raw['brier']:.4f} / {raw['ece']:.4f}, "
            f"after {scaled['nll']:.4f} / {scaled['brier']:.4f} / {scaled['ece']:.4f}",
        ]
    ]
    if checks.get("G4_section_ablation"):
        section = checks["G4_section_ablation"]["section_head"]["scores"]
        financial = ("assets", "liabilities", "equity", "revenue", "expenses")
        average = sum(section["per_class"][name] for name in financial) / len(financial)
        stress.append(
            [
                "Section head with statement and section text hidden",
                f"Macro-F1 {average:.4f} on the five financial sections, {section['macro_f1']:.4f} with the weak sixth one, "
                f"\"other\" ({section['per_class']['other']:.4f}); answered {section['answered']:,} of "
                f"{section['n']:,}, {section['wrong']} wrong",
            ]
        )
    if checks.get("G7_split"):
        split = checks["G7_split"]["v25p"]["totals"]
        stress.append(
            [
                "Captions split over two rows, plus typos",
                f"{split.get('correct', 0)}/{split.get('total', 0)} correct, {split.get('wrong', 0)} wrong",
            ]
        )
    if checks.get("G6_title_rescue"):
        rescue = checks["G6_title_rescue"]
        stress.append(
            [
                "Untitled sheets recognised",
                f"{rescue['dev_rescued_correct']}/{rescue['dev_total']} Region I sheets, {rescue['dev_wrong_role']} wrong; "
                f"{rescue['ood_false_rescues']} false matches on {rescue['ood_total']} unrelated sheets",
            ]
        )
    parts = [
        "<h2>Classification</h2>",
        "<p>Every row is scored by a model that never saw its municipality.</p>",
        table(["Rows", "Macro-F1", "Labelled", "Answered", "Wrong"], scores),
        "<h2>Stress Tests</h2>",
        table(["Test", "Result"], stress),
    ]
    if training:
        parts += [
            "<h2>Training Folds</h2>",
            table(
                ["Fold", "Rows", "Seconds", "Peak VRAM Train (GB)", "Peak VRAM Inference (GB)"],
                [
                    [
                        name,
                        fold.get("rows", fold.get("train_rows")),
                        fold.get("seconds", fold.get("train_seconds")),
                        fold.get("peak_vram_gb"),
                        fold.get("peak_vram_inference_gb"),
                    ]
                    for name, fold in sorted(training["folds"].items())
                ],
            ),
        ]
    return "".join([*parts, "<h2>Caveats</h2><ul>", *(f"<li>{escapeHtml(caveat)}</li>" for caveat in CAVEATS), "</ul>"])


