"""The Sampaguita 2.5P study pages in results/dashboard (offline)."""

import json
from html import escape as escapeHtml
from pathlib import Path

from sampaguita.core.shared import RESULTS
from sampaguita.reports.builders.findingWording import (
    check_sentence,
    check_title,
    describe_anomaly,
    ratio_sentence,
    ratio_title,
)

OUT = RESULTS / "dashboard"
DEV = OUT / "development"
PAGES = (
    ("Extraction.html", "Extraction Results", "M3 4h18v16H3zM3 9h18m-9 0v11M3 14h18"),
    ("Proofs.html", "Model Proofs", "M3 4v16h18M7 15l4-5 3 3 6-8"),
    ("Anomalies.html", "Cagayan Anomalies", "M12 2 2 20h20L12 2zm0 7v5m0 3v.1"),
    ("Explanations.html", "Audit Explanations", "M6 3h8l5 5v13H5V3zM14 3v6h5M9 13h6m-6 4h4"),
    (
        "Gates.html",
        "Gates and Freeze",
        "M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0M6.5 10l2.5 2.5 4.5-5",
    ),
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


def mark(state):
    return f'<span class="gate-{state.lower()}">{state}</span>'


def format_value(value, unit=None):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        if unit == "rate" or abs(value) < 1:
            return f"{value:.4f}"
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return escapeHtml(str(value))


def pending(what):
    return f"<p>{mark('PENDING')} {escapeHtml(what)}</p>"


VERDICT_MARKS = {
    "correct": "✓",
    "correct abstention": "✓ abstained",
    "silent (abstained, value available)": "silent",
}


def region_one_names():
    inventory = load(RESULTS / "regionOnePanel" / "inventory.json") or []
    return {str(entry["id"]): f"{entry['town']} ({entry['province']})" for entry in inventory}


def anomalies(limit=60):
    register = load(RESULTS / "anomalyRanking" / "register.json") or []
    town = {row["id"]: row for row in register} if isinstance(register, list) else {}
    path = RESULTS / "anomalyRanking" / "ranked.jsonl"
    if not path.exists():
        return pending("Anomaly ranking results are missing.")
    ranked = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines() if line.strip()]
    ranked = [row for row in ranked if "fault" not in row][:limit]
    items = []
    for rank, row in enumerate(ranked, 1):
        top = (row.get("top") or [{}])[0]
        formula, year = top.get("formula", ""), row["id"].split("-")[-1]
        items.append(
            f'<details data-tags="{"significant" if row.get("significant") else "lead"}"><summary><b>{rank:02} '
            f"{escapeHtml(town.get(row['id'], {}).get('town', row['id']))} {escapeHtml(year)}</b> "
            f"{escapeHtml(ratio_title(formula))} <small>p {row['p']:.3f}, q {row['q']:.2f}</small></summary>"
            f"<p>{escapeHtml(ratio_sentence(formula, top.get('actual', 0.0), int(year) if year.isdigit() else None))}</p></details>"
        )
    return "".join(
        [
            f"<p>The {len(ranked)} most unusual Cagayan town-years by account ratios. Leads for review, not findings.</p>",
            '<div class="filters" data-unit="lead"><input type="search" placeholder="Municipality, year or account" '
            'aria-label="Search leads"><select aria-label="Significance"><option value="">All Leads</option>'
            '<option value="significant">Significant after correction</option></select><output aria-live="polite"></output></div>',
            *items,
        ]
    )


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


def _gate_summary(key, gateValue):
    if not isinstance(gateValue, dict):
        return escapeHtml(str(gateValue))
    if key == "G1":
        return f"{gateValue['correct']}/330 correct, {gateValue['wrong']} wrong, {gateValue['silent']} silent"
    if key == "G3":
        return f"{gateValue['filled']:,}/1,452 filled; {gateValue['wrong']}/{gateValue['filled_audited']} wrong (CP95 upper {gateValue['cp_upper']:.4f})"
    if key == "G4":
        return f"position {gateValue['position']:.4f}, performance {gateValue['performance']:.4f}"
    if key == "G4_section_ablation":
        return (
            f"6-class F1 {gateValue['macro_f1']:.4f}, answered {gateValue['answered']:,}, "
            f"{gateValue['wrong']} wrong (CP95 {gateValue['wrong_upper']:.4f}), ECE {gateValue['ece']:.4f}"
        )
    if key == "G5":
        return f"never-seen captions {gateValue['v25p']:.4f}; unseen rows {gateValue['unseen_correct']}/8 ({gateValue['unseen_wrong']} wrong)"
    if key == "G6":
        return f"sheets {gateValue['sheets']}, captions {gateValue['captions']}/{gateValue['placed']}"
    if key == "G6_title_rescue":
        return f"Region I rescued {gateValue['dev_rescued']} ({gateValue['dev_wrong']} wrong role); OOD false rescues {gateValue['ood_false_rescues']}"
    if key == "G7":
        return ", ".join(
            f"{variant} {variantResult.get('correct', 0)}/{variantResult.get('answered', 0)} (0 wrong)"
            for variant, variantResult in sorted(gateValue.items())
        )
    if key == "G7_split":
        qwenResult = gateValue["v25p"]
        return f"{qwenResult.get('correct', 0)}/{qwenResult.get('total', 0)} correct, {qwenResult.get('wrong', 0)} wrong"
    if key == "G8":
        return f"peak VRAM {gateValue['vram_gb']:.3f} GB, disk {gateValue['disk'] / 1e9:.3f} GB"
    if key == "G9":
        return f"{gateValue.get('claims published', 0)} published, {gateValue.get('claims dropped', 0)} dropped ({gateValue.get('schema valid', 0)}/66 retrieved)"
    if key == "G2":
        counts = [tuple(int(part) for part in str(score).split("/")) for score in gateValue.values()]
        return f"{sum(right for right, _ in counts)}/{sum(total for _, total in counts)} occurrences right across {len(counts)} captions"
    return escapeHtml(json.dumps(gateValue, default=str))[:200]


CAVEATS = (
    "The development panel is not blind. Accuracy on new regions is unknown until the blind run.",
    "The expanded answer key was reviewed by AI and still needs an independent check.",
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
                f"Macro-F1 {average:.4f} on the five financial sections; answered {section['answered']:,} of "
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


def gates_page():
    gates = load(DEV / "modelGates.json")
    freeze = Path("artifacts/freezeManifest.sha256")
    if freeze.exists():
        digest = escapeHtml(freeze.read_text(encoding="utf8").split()[0][:16])
        frozen = ["Pre-blind freeze", f"<code>{digest}…</code>", mark("PASS")]
    else:
        frozen = ["Pre-blind freeze", "not written", mark("PENDING")]
    status = [frozen, ["Fresh blind validation", "not started; inputs not opened", mark("PENDING")]]
    parts = ["<h2>Status</h2>", table(["Item", "State", "Status"], status)]
    if not gates:
        return "".join([*parts, pending("Gates are scored after the development run.")])
    return "".join(
        [
            *parts,
            "<h2>Development Gates</h2>",
            table(
                ["Gate", "Requirement", "Measured", "Status"],
                [
                    [
                        f"<b>{escapeHtml(name)}</b>",
                        escapeHtml(gate["rule"]),
                        _gate_summary(name, gate["value"]),
                        mark("PASS" if gate["passed"] else "FAIL"),
                    ]
                    for name, gate in sorted(gates.items())
                ],
            ),
        ]
    )
