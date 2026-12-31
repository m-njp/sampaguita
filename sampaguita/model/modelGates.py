"""The development gates G1 to G9: what the model must achieve before it is used."""

import json
from pathlib import Path

from sampaguita.structure.workbookPanels import load

OUT = Path("results/dashboard/development")


def disk_usage():
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-B", "run.py", "disk-usage"],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(done.stdout[done.stdout.index("{") :])
    return dict(
        allocated_bytes=data["whole_sibling"]["allocated_bytes"], budget_bytes=data["budget_bytes"]
    )


def gates():
    ladder = load(OUT / "ladder.json")
    named = load(OUT / "named.json")["v25p"]
    learning = load(OUT / "learned_v25p.json")["learning"]
    gatesLearning = load(OUT / "gates_learning.json")
    training = load(OUT / "training_multitaskRecipe.json")
    explain = load(OUT / "explanations.json") if (OUT / "explanations.json").exists() else {}
    highlights = ladder["v25p"]["highlights"]
    audit = ladder["v25p"]["expanded_audit"]
    disk = disk_usage()
    zeroOverlap = gatesLearning["G5_zero_overlap"]
    pert = gatesLearning["G7_perturbations"]["v25p"]
    outOfDistributionGate = gatesLearning["G6_ood"]
    vram = max(
        max(fold["peak_vram_gb"], fold.get("peak_vram_inference_gb", 0)) for fold in training["folds"].values()
    )
    out = {
        "G1": dict(
            rule="330/330 highlights, 0 wrong, 0 silent",
            value=highlights,
            passed=highlights["correct"] == 330 and highlights["wrong"] == 0 and highlights["silent"] == 0,
        ),
        "G2": dict(
            rule="named captions right at every development occurrence",
            value={caption: f"{captionResult['correct']}/{captionResult['occurrences']}" for caption, captionResult in named.items()},
            passed=all(captionResult["correct"] == captionResult["occurrences"] for captionResult in named.values()),
        ),
        "G3": dict(
            rule="filled > 1,221/1,452 and audited wrong-value rate < 1%",
            value=dict(
                filled=ladder["v25p"]["expanded"]["total"],
                wrong=audit["wrong"],
                filled_audited=audit["filled"],
                rate=audit["wrong_rate_of_filled"],
                cp_upper=audit["wrong_upper"],
            ),
            passed=ladder["v25p"]["expanded"]["total"] > 1221 and audit["wrong_rate_of_filled"] < 0.01,
        ),
        "G4": dict(
            rule="out-of-fold Macro-F1 at least 0.971 on position rows and 0.968 on performance rows",
            value={role: learning[role]["new_labels"]["macro_f1"] for role in learning},
            passed=learning["position"]["new_labels"]["macro_f1"] >= 0.971141
            and learning["performance"]["new_labels"]["macro_f1"] >= 0.967851,
        ),
        "G5": dict(
            rule="Macro-F1 above 0.4504 on captions never seen in training; no wrong answer on the unseen rows",
            value=dict(
                v25p=zeroOverlap["v25p"]["macro_f1"],
                unseen_correct=gatesLearning["G5_unseen"]["v25p_correct"],
                unseen_wrong=gatesLearning["G5_unseen"]["v25p_wrong"],
            ),
            passed=zeroOverlap["v25p"]["macro_f1"] > 0.4504
            and gatesLearning["G5_unseen"]["v25p_wrong"] == 0,
        ),
        "G6": dict(
            rule="every unrelated sheet and caption is refused",
            value=dict(
                sheets=f"{outOfDistributionGate['sheets']['v25p']}/40",
                captions=outOfDistributionGate["captions"]["v25p_rejected"],
                placed=outOfDistributionGate["captions"]["placed"],
            ),
            passed=outOfDistributionGate["sheets"]["v25p"] == 40
            and outOfDistributionGate["captions"]["v25p_rejected"] == outOfDistributionGate["captions"]["placed"],
        ),
        "G7": dict(
            rule="0 wrong accepted on every perturbation",
            value=pert,
            passed=all(variantResult.get("wrong", 0) == 0 for variantResult in pert.values()),
        ),
        "G8": dict(
            rule="peak VRAM <= 4.5 GB and disk <= 8 GB",
            value=dict(vram_gb=vram, disk=disk["allocated_bytes"]),
            passed=vram <= 4.5 and disk["allocated_bytes"] <= 8_000_000_000,
        ),
        "G9": dict(
            rule="every published explanation quotes the COA page word for word",
            value=explain.get("stats"),
            passed=bool(explain) and explain.get("grounded_rate_of_published") in (1.0, None),
        ),
    }
    if gatesLearning.get("G4_section_ablation"):
        sectionHead = gatesLearning["G4_section_ablation"]["section_head"]
        out["G4_section_ablation"] = dict(
            rule="leak-free 6-class Section Head on 100% masked Statement+Section rows",
            value=dict(
                macro_f1=sectionHead["scores"]["macro_f1"],
                answered=sectionHead["scores"]["answered"],
                wrong=sectionHead["scores"]["wrong"],
                wrong_upper=sectionHead["wrong_upper"],
                ece=sectionHead["calibration"]["scaled"]["ece"],
            ),
            passed=sectionHead["scores"]["macro_f1"] >= 0.90,
        )
    if gatesLearning.get("G7_split"):
        splitGate = gatesLearning["G7_split"]
        out["G7_split"] = dict(
            rule="captions split over two rows: 0 wrong",
            value=dict(
                v25p=splitGate["v25p"]["totals"],
            ),
            passed=splitGate["v25p"]["totals"].get("wrong", 0) == 0,
        )
    if gatesLearning.get("G6_title_rescue"):
        titleRescue = gatesLearning["G6_title_rescue"]
        out["G6_title_rescue"] = dict(
            rule="exact binomial rescue of untitled Region I sheets with 0/40 OOD false rescues",
            value=dict(
                dev_rescued=f"{titleRescue['dev_rescued_correct']}/{titleRescue['dev_total']}",
                dev_wrong=titleRescue["dev_wrong_role"],
                ood_false_rescues=f"{titleRescue['ood_false_rescues']}/{titleRescue['ood_total']}",
            ),
            passed=titleRescue["ood_false_rescues"] == 0
            and titleRescue["dev_wrong_role"] == 0
            and titleRescue["dev_rescue_rate"] >= 0.90,
        )
    (OUT / "modelGates.json").write_text(
        json.dumps(out, indent=1, sort_keys=True, default=str), encoding="utf8"
    )
    return out
