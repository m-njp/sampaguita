"""Statement reader: Qwen3-0.6B reads a whole statement and matches each line to a written account definition.

The page is given twice, so on the second pass every line attends to all the others. A line and a definition are
encoded by the same network and compared, which lets a caption nobody has listed match the meaning it is closest to.
Neural environment, strictly offline. No peso amount is ever part of a page.
"""

import json
import math
import random
import time
from pathlib import Path

import numpy as np
import torch

from sampaguita.model import qwenClassifier
from sampaguita.model.classNames import LABELS, NONE, PERFORMANCE, POSITION, SECTIONS
from sampaguita.model.pageFiles import read_pages
from sampaguita.model.statementWording import SPLITS, Wording, reworded_views, varied, with_feedback

ROOT = Path("artifacts/model/statementReader")
DEFINITIONS = Path("reference/accountDefinitions.json")
SECTION_MEANINGS = {
    "assets": "Section of things the entity owns.",
    "liabilities": "Section of debts and obligations.",
    "equity": "Section of what is left for the owners or government.",
    "revenue": "Section of income earned.",
    "expenses": "Section of costs of the year.",
    "other": "Outside these sections, such as transfers and final results.",
}
WIDTH = 256
EPOCHS = 5
BATCH = 3
LEARNING_RATE = 2e-4
HEAD_RATE = 1e-3
SECTION_WEIGHT = 0.3
SMOOTHING = 0.03
LORA = dict(
    r=16,
    lora_alpha=32,
    lora_dropout=0.05,
    target_modules=r"(?:.*\.)?layers\.(?:1[4-9]|2[0-7])\.self_attn\.(?:q|k|v|o)_proj",
)
LORA_ALL = dict(LORA, target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
RECIPES = {"upper": LORA, "all": LORA_ALL}
ROLE_NAMES = {"position": "Statement of financial position", "performance": "Statement of financial performance"}
ROLE_LABELS = {"position": POSITION, "performance": PERFORMANCE}


class Reader(torch.nn.Module):
    def __init__(self, core, size):
        super().__init__()
        self.core = core
        self.line = torch.nn.Linear(size, WIDTH)
        self.meaning = torch.nn.Linear(size, WIDTH)
        self.sectionLine = torch.nn.Linear(size, WIDTH)
        self.sharpness = torch.nn.Parameter(torch.tensor(math.log(12.0)))

    def hidden(self, sequences, pad):
        inputIds, attentionMask = qwenClassifier.collate_seqs(sequences, pad)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            return self.core(input_ids=inputIds, attention_mask=attentionMask).last_hidden_state.float()

    def meanings(self, sequences, pad):
        states = self.hidden(sequences, pad)
        last = torch.tensor([len(sequence) - 1 for sequence in sequences], device=states.device)
        return torch.nn.functional.normalize(self.meaning(states[torch.arange(len(sequences), device=states.device), last]), dim=-1)

    def forward(self, sequences, ends, meanings, pad):
        states = self.hidden(sequences, pad)
        lines = torch.cat([states[position, places] for position, places in enumerate(ends)])
        scale = self.sharpness.clamp(max=math.log(30.0)).exp()
        accounts, sections = meanings[: len(LABELS)], meanings[len(LABELS) :]
        lineView = torch.nn.functional.normalize(self.line(lines), dim=-1)
        sectionView = torch.nn.functional.normalize(self.sectionLine(lines), dim=-1)
        return scale * lineView @ accounts.T, scale * sectionView @ sections.T


def new_reader(folder=None, recipe="upper"):
    from peft import LoraConfig, PeftModel, get_peft_model
    from safetensors.torch import load_file
    from transformers import Qwen3Model

    qwenClassifier.seed_all()
    core = Qwen3Model.from_pretrained(qwenClassifier.WEIGHTS, dtype=torch.bfloat16, local_files_only=True, use_kernels=False)
    core.config.use_cache = False
    size = core.config.hidden_size
    if recipe == "all" and not folder:
        core.activation_checkpointing_enable(activation_checkpointing_kwargs={"use_reentrant": False})
    core = PeftModel.from_pretrained(core, folder) if folder else get_peft_model(core, LoraConfig(**RECIPES[recipe]))
    reader = Reader(core, size)
    if folder:
        reader.load_state_dict(load_file(Path(folder) / "heads.safetensors"), strict=False)
    for parameter in reader.parameters():
        if parameter.requires_grad:
            parameter.data = parameter.data.float()
    return reader.cuda()


def save_reader(reader, folder):
    from safetensors.torch import save_file

    reader.core.save_pretrained(folder)
    heads = {name: value.detach().cpu().contiguous() for name, value in reader.state_dict().items() if not name.startswith("core.")}
    save_file(heads, Path(folder) / "heads.safetensors")


class Encoder:
    """Turns pages and definitions into tokens, remembering where each line ends on the second reading."""

    def __init__(self):
        self.tokenizer = qwenClassifier.tokenizer()
        self.pad = self.tokenizer.pad_token_id
        self.memory = {}
        self.definitions = json.loads(DEFINITIONS.read_text(encoding="utf8"))

    def tokens(self, text):
        if text not in self.memory:
            self.memory[text] = self.tokenizer(text, add_special_tokens=False)["input_ids"]
        return self.memory[text]

    def page(self, page, showTitle=True, showLevels=True):
        title = ROLE_NAMES[page["role"]] if showTitle else "Financial statement"
        sequence = list(self.tokens(f"{title}\nFirst reading:\n"))
        for line in page["lines"]:
            sequence += self.tokens(line["caption"] + "\n")
        sequence += self.tokens("Second reading, decide what each line means:\n")
        ends = []
        for line in page["lines"]:
            detail = line["level"] if showLevels or not line["amount"] else "amount"
            sequence += self.tokens(f"{line['caption']} [{detail}] =>")
            ends.append(len(sequence) - 1)
            sequence += self.tokens("\n")
        return sequence, ends

    def meanings(self, chooser=None):
        texts = []
        for label in LABELS:
            entry = self.definitions[label]
            meaning = chooser.choice(entry["meanings"]) if chooser else " ".join(entry["meanings"])
            texts.append(f"Meaning of a statement line: {entry['name']}. {meaning} =>")
        texts += [f"Meaning of a statement section: {section}. {SECTION_MEANINGS[section]} =>" for section in SECTIONS]
        return [self.tokens(text) for text in texts]


def allowed_mask(page, strict):
    """Accounts a line may hold: by printed structure when strict, otherwise any account of the statement."""
    rows = []
    for line in page["lines"]:
        names = line["allowed"] if strict and line["allowed"] else (*ROLE_LABELS[page["role"]], NONE)
        rows.append([label in names for label in LABELS])
    return torch.tensor(rows)


def targets(page):
    labels = [LABELS.index(line["label"]) if line["amount"] and line["label"] else -1 for line in page["lines"]]
    sections = [SECTIONS.index(line["section"]) if line["amount"] and line["section"] in SECTIONS else -1 for line in page["lines"]]
    return torch.tensor(labels), torch.tensor(sections)


def class_weights(pages):
    counts = np.ones(len(LABELS))
    for page in pages:
        for line in page["lines"]:
            if line["amount"] and line["label"]:
                counts[LABELS.index(line["label"])] += 1
    weights = np.sqrt(counts.sum() / (len(LABELS) * counts))
    return torch.tensor(weights / weights.mean(), dtype=torch.float32).cuda()


def feedback_loss(logits, preferences):
    """The owner preferred one meaning over another for a line, so the preferred one must score higher by a margin."""
    losses = [torch.nn.functional.softplus(2.0 - (logits[line, better] - logits[line, worse])) for line, better, worse in preferences]
    return torch.stack(losses).mean() if losses else logits.new_tensor(0.0)


def train_reader(encoder, pages, fold, log=print, epochs=EPOCHS, recipe="upper"):
    training = with_feedback([page for page in pages if page["fold"] != fold])
    wording, chooser = Wording(fold, heldOut=False), random.Random(qwenClassifier.SEED + (fold if fold is not None else 99))
    reader = new_reader(recipe=recipe)
    heads = [value for name, value in reader.named_parameters() if value.requires_grad and not name.startswith("core.")]
    adapters = [value for name, value in reader.named_parameters() if value.requires_grad and name.startswith("core.")]
    optimizer = torch.optim.AdamW([dict(params=adapters, lr=LEARNING_RATE), dict(params=heads, lr=HEAD_RATE)], weight_decay=0.02)
    total = epochs * math.ceil(len(training) / BATCH)
    schedule = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda step: min((step + 1) / 40, max(0.0, (total - step) / max(1, total - 40))))
    weights = class_weights(training)
    reader.train()
    started, step, recent = time.perf_counter(), 0, []
    for _ in range(epochs):
        order = training[:]
        chooser.shuffle(order)
        for start in range(0, len(order), BATCH):
            batch = [varied(page, wording, chooser) for page in order[start : start + BATCH]]
            encoded = [encoder.page(page, chooser.random() > 0.2, chooser.random() > 0.3) for page in batch]
            meanings = reader.meanings(encoder.meanings(chooser), encoder.pad)
            logits, sectionLogits = reader([item[0] for item in encoded], [item[1] for item in encoded], meanings, encoder.pad)
            mask = torch.cat([allowed_mask(page, chooser.random() < 0.5) for page in batch]).cuda()
            labels, sections = (torch.cat(parts).cuda() for parts in zip(*(targets(page) for page in batch), strict=True))
            known = labels >= 0
            mask[known, labels[known]] = True
            loss = qwenClassifier.masked_cross_entropy(logits[known], labels[known], mask[known], weight=weights, labelSmoothing=SMOOTHING)
            hasSection = sections >= 0
            if hasSection.any():
                loss = loss + SECTION_WEIGHT * torch.nn.functional.cross_entropy(sectionLogits[hasSection], sections[hasSection])
            lines = [line for page in batch for line in page["lines"]]
            preferences = [
                (position, LABELS.index(line["label"]), LABELS.index(line["rejected"]))
                for position, line in enumerate(lines)
                if line.get("rejected") in LABELS
            ]
            loss = loss + feedback_loss(logits, preferences)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(adapters + heads, 1.0)
            optimizer.step()
            schedule.step()
            optimizer.zero_grad(set_to_none=True)
            recent.append(float(loss.detach()))
            step += 1
            if step % 100 == 0 or step == total:
                log(
                    f"fold {fold} step {step}/{total} loss {np.mean(recent):.4f} {time.perf_counter() - started:.0f}s "
                    f"peak {torch.cuda.max_memory_allocated() / 1e9:.2f} GB"
                )
                recent = []
    return reader


@torch.no_grad()
def infer(reader, encoder, pages, showTitle=True):
    """Row ids, account scores and section scores for every line that carries an amount."""
    reader.eval()
    meanings = reader.meanings(encoder.meanings(), encoder.pad)
    ids, logits, sectionLogits = [], [], []
    for start in range(0, len(pages), 6):
        batch = pages[start : start + 6]
        encoded = [encoder.page(page, showTitle) for page in batch]
        scores, sectionScores = reader([item[0] for item in encoded], [item[1] for item in encoded], meanings, encoder.pad)
        keep = [position for position, line in enumerate(line for page in batch for line in page["lines"]) if line["amount"]]
        ids += [line["id"] for page in batch for line in page["lines"] if line["amount"]]
        logits.append(scores[keep].cpu().numpy())
        sectionLogits.append(sectionScores[keep].cpu().numpy())
    return ids, np.concatenate(logits), np.concatenate(sectionLogits)


def scores_of(reader, encoder, pages):
    ids, logits, sectionLogits = infer(reader, encoder, pages)
    lines = [line for page in pages for line in page["lines"] if line["amount"]]
    return dict(
        ids=np.array(ids),
        logits=logits,
        sec_logits=sectionLogits,
        phrases=np.array([line.get("phrase") or "" for line in lines]),
        labels=np.array([line["label"] or "" for line in lines]),
        maha=np.zeros(len(ids)),
        base_cos=np.full(len(ids), np.nan),
    )


def train(folds, root=ROOT, recipe="upper"):
    """run.py reader --train: one reader per fold of towns, each scored on towns and phrases it never saw."""
    qwenClassifier.verify_weights()
    encoder, pages = Encoder(), read_pages()
    for fold in folds:
        torch.cuda.reset_peak_memory_stats()
        reader = train_reader(encoder, pages, fold, qwenClassifier.print_log, recipe=recipe)
        save_reader(reader, root / f"fold{fold}")
        held = [page for page in pages if page["fold"] == fold]
        np.savez(root / f"oof{fold}.npz", **scores_of(reader, encoder, held))
        np.savez(root / f"reworded{fold}.npz", **scores_of(reader, encoder, reworded_views(held, fold)))
        del reader
        torch.cuda.empty_cache()


def score_challenges(folder=ROOT / "challenges", root=ROOT):
    """run.py reader --challenges: each challenge page by the fold that never saw its town, outside pages by every fold."""
    encoder = Encoder()
    challenges = {path.name.removesuffix("Pages.jsonl"): read_pages(path) for path in sorted(Path(folder).glob("*Pages.jsonl"))}
    stacks = {}
    for fold in range(SPLITS):
        reader = new_reader(root / f"fold{fold}")
        for name, pages in challenges.items():
            outside = "url" in pages[0]
            wanted = {line["id"] for page in pages for line in page["lines"]} if outside else {page["id"] for page in pages}
            place = stacks.setdefault(name, {})
            mine = sorted((page for page in pages if outside or page["fold"] == fold), key=lambda page: len(page["lines"]))
            for row, values in zip(*infer(reader, encoder, mine)[:2], strict=True) if mine else ():
                if row in wanted:
                    place.setdefault(row, np.full((SPLITS, len(LABELS)), np.nan, dtype=np.float32))[fold] = values
        qwenClassifier.print_log(f"fold {fold} scored")
        del reader
        torch.cuda.empty_cache()
    for name, place in stacks.items():
        np.savez(Path(folder) / f"{name}.npz", ids=np.array(list(place)), logits=np.stack(list(place.values()), axis=1))


def score(pagesPath, out, folds=range(SPLITS), root=ROOT):
    """run.py reader --score: scores for new pages from every fold, stacked."""
    encoder, pages, stacked = Encoder(), read_pages(pagesPath), []
    for fold in folds:
        reader = new_reader(root / f"fold{fold}")
        stacked.append(infer(reader, encoder, pages))
        del reader
        torch.cuda.empty_cache()
    np.savez(
        out,
        ids=np.array(stacked[0][0]),
        logits=np.stack([item[1] for item in stacked]),
        sec_logits=np.stack([item[2] for item in stacked]),
        phrases=np.array([line.get("phrase") or "" for page in pages for line in page["lines"] if line["amount"]]),
    )
