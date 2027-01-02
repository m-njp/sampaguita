import json
import math
import random
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch

from sampaguita.model import qwenClassifier
from sampaguita.model.matchingScores import decide
from sampaguita.model.statementReader import RECIPES
from sampaguita.model.summaryMentions import ROOT, load

WIDTH = 256
BATCH = 24
NEGATIVES = 16
MINED = 48
EPOCHS = 6
LEARNING_RATE = 2e-4
HEAD_RATE = 1e-3
MOST_TOKENS = 220
MOST_MEMORY = 4.5e9
AT_ONCE = 6
LOG_EVERY = 10
TASK_MENTION = "Which workbook line does this amount belong to? "
TASK_CELL = "Workbook line: "


class Matcher(torch.nn.Module):
    def __init__(self, core, size):
        super().__init__()
        self.core = core
        self.mention = torch.nn.Linear(size, WIDTH)
        self.cell = torch.nn.Linear(size, WIDTH)
        self.nothing = torch.nn.Parameter(torch.randn(WIDTH) / math.sqrt(WIDTH))
        self.sharpness = torch.nn.Parameter(torch.tensor(math.log(14.0)))

    def states(self, sequences, pad):
        inputIds, attentionMask = qwenClassifier.collate_seqs(sequences, pad)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            return self.core(input_ids=inputIds, attention_mask=attentionMask).last_hidden_state

    def last(self, sequences, pad):
        states = self.states(sequences, pad)
        ends = torch.tensor([len(sequence) - 1 for sequence in sequences], device=states.device)
        return states[torch.arange(len(sequences), device=states.device), ends].float()

    def views(self, sequences, pad, kind):
        head = self.mention if kind == "mention" else self.cell
        return torch.nn.functional.normalize(head(self.last(sequences, pad)), dim=-1)

    def scale(self):
        return self.sharpness.clamp(max=math.log(60.0)).exp()


class Tokens:
    def __init__(self):
        self.tokenizer = qwenClassifier.tokenizer()
        self.pad = self.tokenizer.pad_token_id
        self.memory = {}

    def read(self, texts, task):
        missing = [text for text in dict.fromkeys(texts) if (task, text) not in self.memory]
        if missing:
            encoded = self.tokenizer([f"{task}{text} =>" for text in missing], add_special_tokens=False)["input_ids"]
            self.memory |= {(task, text): sequence[-MOST_TOKENS:] for text, sequence in zip(missing, encoded, strict=True)}
        return [self.memory[task, text] for text in texts]


def limit_memory():
    torch.cuda.set_per_process_memory_fraction(min(1.0, MOST_MEMORY / torch.cuda.get_device_properties(0).total_memory))


def new_core():
    from transformers import Qwen3Model

    qwenClassifier.seed_all()
    core = Qwen3Model.from_pretrained(qwenClassifier.WEIGHTS, dtype=torch.bfloat16, local_files_only=True, use_kernels=False)
    core.config.use_cache = False
    return core


def new_matcher(folder=None, recipe="upper"):
    from peft import LoraConfig, PeftModel, get_peft_model
    from safetensors.torch import load_file

    core = new_core()
    size = core.config.hidden_size
    if not folder:
        core.activation_checkpointing_enable(activation_checkpointing_kwargs={"use_reentrant": False})
    core = PeftModel.from_pretrained(core, folder) if folder else get_peft_model(core, LoraConfig(**RECIPES[recipe]))
    matcher = Matcher(core, size)
    if folder:
        matcher.load_state_dict(load_file(Path(folder) / "heads.safetensors"), strict=False)
    for parameter in matcher.parameters():
        if parameter.requires_grad:
            parameter.data = parameter.data.float()
    return matcher.cuda()


def save_matcher(matcher, folder):
    from safetensors.torch import save_file

    matcher.core.save_pretrained(folder)
    heads = {name: value.detach().cpu().contiguous() for name, value in matcher.state_dict().items() if not name.startswith("core.")}
    save_file(heads, Path(folder) / "heads.safetensors")


@torch.no_grad()
def encode_all(read, texts, tokens, task, mostAtOnce=12_000):
    sequences = tokens.read(texts, task)
    order = sorted(range(len(texts)), key=lambda position: len(sequences[position]))
    out, start = [None] * len(texts), 0
    while start < len(order):
        end = start + 1
        while end < len(order) and len(sequences[order[end]]) * (end + 1 - start) <= mostAtOnce:
            end += 1
        places = order[start:end]
        for place, view in zip(places, read([sequences[place] for place in places]).cpu().numpy(), strict=True):
            out[place] = view
        start = end
    return np.stack(out)


def cell_views(read, reports, tokens):
    texts = sorted({text for report in reports.values() for text in report["cells"]})
    views = encode_all(read, texts, tokens, TASK_CELL)
    index = {text: place for place, text in enumerate(texts)}
    return {key: views[[index[text] for text in report["cells"]]] for key, report in reports.items()}


def rank(matcher, tokens, mentions, reports):
    matcher.eval()
    cells = cell_views(lambda batch: matcher.views(batch, tokens.pad, "cell"), reports, tokens)
    views = encode_all(lambda batch: matcher.views(batch, tokens.pad, "mention"), [mention["text"] for mention in mentions], tokens, TASK_MENTION)
    nothing = torch.nn.functional.normalize(matcher.nothing, dim=0).detach().cpu().numpy()
    scale = float(matcher.scale().detach())
    for mention, view in zip(mentions, views, strict=True):
        key = mention["town"], mention["reportYear"]
        yield mention, scale * cells[key] @ view, scale * float(nothing @ view), reports[key]["groups"]


def write_scores(name, part, answers):
    folder = ROOT / "scores"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{name}-{part}.jsonl").open("w", encoding="utf8", newline="\n") as stream:
        for answer in answers:
            stream.write(json.dumps(answer) + "\n")


def score(matcher, tokens, name, part, data=None):
    mentions, reports = data or load(part)
    answers = []
    for mention, scores, nothing, groups in rank(matcher, tokens, mentions, reports):
        cell, sure = decide(scores, nothing, groups)
        answers.append(dict(id=mention["id"], cell=cell, sure=round(sure, 6)))
    write_scores(name, part, answers)
    return answers


def quick_look(answers, mentions):
    labels = {mention["id"]: mention["label"] for mention in mentions}
    rows = sorted(((answer["sure"], answer["cell"] in labels[answer["id"]]) for answer in answers if answer["cell"] is not None and labels[answer["id"]] is not None), reverse=True)
    known = sum(bool(label) for label in labels.values())
    best = right = 0
    for place, (_, isRight) in enumerate(rows, 1):
        right += isRight
        if place - right <= 0.01 * place:
            best = right
    return sum(isRight for _, isRight in rows) / known, best / known


def sample(mentions, chooser):
    known = [mention for mention in mentions if mention["label"]]
    nowhere = [mention for mention in mentions if mention["label"] == []]
    counts = Counter(mention["row"].lower() for mention in known)
    weights = [1 / math.sqrt(counts[mention["row"].lower()]) for mention in known]
    chosen = chooser.choices(known, weights=weights, k=len(known)) + chooser.sample(nowhere, min(len(nowhere), len(known) // 3))
    chooser.shuffle(chosen)
    return chosen


def mine(matcher, tokens, mentions, reports):
    hard = {}
    for mention, scores, _, _ in rank(matcher, tokens, mentions, reports):
        right = set(mention["label"])
        hard[mention["id"]] = [int(place) for place in np.argsort(-scores)[: MINED + len(right)] if int(place) not in right][:MINED]
    return hard


def loss_of(matcher, tokens, batch, offered, goals):
    views = matcher.views(tokens.read([mention["text"] for mention in batch], TASK_MENTION), tokens.pad, "mention")
    different = list(dict.fromkeys(text for texts in offered for text in texts))
    index = {text: place for place, text in enumerate(different)}
    cellViews = matcher.views(tokens.read(different, TASK_CELL), tokens.pad, "cell")
    nothing = torch.nn.functional.normalize(matcher.nothing, dim=0)
    widest = max(len(texts) for texts in offered)
    logits = views.new_full((len(batch), widest + 1), -1e4)
    for position, texts in enumerate(offered):
        logits[position, : len(texts)] = matcher.scale() * cellViews[[index[text] for text in texts]] @ views[position]
        logits[position, widest] = matcher.scale() * nothing @ views[position]
    goal = torch.tensor([widest if answer < 0 else answer for answer in goals], device=logits.device)
    return torch.nn.functional.cross_entropy(logits, goal)


def train(name, recipe="upper", epochs=EPOCHS):
    qwenClassifier.verify_weights()
    limit_memory()
    torch.cuda.reset_peak_memory_stats()
    log, tokens = qwenClassifier.print_log, Tokens()
    everything, reports = load("training")
    mentions = [mention for mention in everything if mention["label"] is not None]
    setting = load("setting")
    chooser = random.Random(qwenClassifier.SEED)
    matcher = new_matcher(recipe=recipe)
    heads = [value for label, value in matcher.named_parameters() if value.requires_grad and not label.startswith("core.")]
    adapters = [value for label, value in matcher.named_parameters() if value.requires_grad and label.startswith("core.")]
    optimizer = torch.optim.AdamW([dict(params=adapters, lr=LEARNING_RATE), dict(params=heads, lr=HEAD_RATE)], weight_decay=0.02)
    total = epochs * math.ceil(len(sample(mentions, random.Random(0))) / BATCH)
    schedule = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda step: min((step + 1) / 30, max(0.02, (total - step) / max(1, total - 30))))
    started, step, recent, best, history = time.perf_counter(), 0, [], -1.0, []
    log(f"{len(mentions)} labelled amounts, {sum(len(report['cells']) for report in reports.values())} workbook lines")
    for epoch in range(epochs):
        hard = mine(matcher, tokens, mentions, reports)
        log(f"Hard wrong lines chosen, {time.perf_counter() - started:.0f}s")
        matcher.train()
        order = sample(mentions, chooser)
        for start in range(0, len(order), BATCH):
            batch = order[start : start + BATCH]
            offered, goals = [], []
            for mention in batch:
                cells = reports[mention["town"], mention["reportYear"]]["cells"]
                pool = hard[mention["id"]]
                wrong = chooser.sample(pool, min(len(pool), NEGATIVES - 4)) + chooser.choices(range(len(cells)), k=4)
                wrong = [place for place in wrong if place not in mention["label"]]
                right = [chooser.choice(mention["label"])] if mention["label"] else []
                offered.append([cells[place] for place in right + wrong])
                goals.append(0 if right else -1)
            lost = 0.0
            for first in range(0, len(batch), AT_ONCE):
                few = slice(first, first + AT_ONCE)
                loss = loss_of(matcher, tokens, batch[few], offered[few], goals[few]) * len(batch[few]) / len(batch)
                loss.backward()
                lost += float(loss.detach())
            torch.nn.utils.clip_grad_norm_(adapters + heads, 1.0)
            optimizer.step()
            schedule.step()
            optimizer.zero_grad(set_to_none=True)
            recent.append(lost)
            step += 1
            if step % LOG_EVERY == 0 or step == total:
                log(f"step {step}/{total} loss {np.mean(recent):.4f} {time.perf_counter() - started:.0f}s peak {torch.cuda.max_memory_allocated() / 1e9:.2f} GB")
                recent = []
        answers = score(matcher, tokens, f"{name}-latest", "setting", setting)
        first, accepted = quick_look(answers, setting[0])
        history.append(dict(epoch=epoch + 1, first_choice=round(first, 4), found=round(accepted, 4)))
        log(f"After round {epoch + 1}: first choice right {first:.1%}, found with at most 1 in 100 wrong {accepted:.1%}")
        if accepted + first / 100 > best:
            best = accepted + first / 100
            save_matcher(matcher, ROOT / name)
            write_scores(name, "setting", answers)
    (ROOT / name / "training.json").write_text(
        json.dumps(dict(recipe=recipe, epochs=epochs, seconds=round(time.perf_counter() - started), peak_vram_gb=round(torch.cuda.max_memory_allocated() / 1e9, 3), history=history), indent=1),
        encoding="utf8",
    )


def score_saved(name, part):
    limit_memory()
    score(new_matcher(ROOT / name), Tokens(), name, part)
    qwenClassifier.print_log(f"{name} scored the {part} towns")


@torch.no_grad()
def score_untrained(part):
    limit_memory()
    tokens, core = Tokens(), new_core().cuda().eval()
    mentions, reports = load(part)

    def read(batch):
        inputIds, attentionMask = qwenClassifier.collate_seqs(batch, tokens.pad)
        states = core(input_ids=inputIds, attention_mask=attentionMask).last_hidden_state.float()
        weights = attentionMask.unsqueeze(-1).float()
        return (states * weights).sum(1) / weights.sum(1)

    cells = cell_views(read, reports, tokens)
    views = encode_all(read, [mention["text"] for mention in mentions], tokens, TASK_MENTION)
    cellMean, mentionMean = np.concatenate(list(cells.values())).mean(0), views.mean(0)
    answers = []
    for mention, view in zip(mentions, views - mentionMean, strict=True):
        offered = cells[mention["town"], mention["reportYear"]] - cellMean
        alike = offered @ view / (np.linalg.norm(offered, axis=1) * np.linalg.norm(view))
        answers.append(dict(id=mention["id"], cell=int(alike.argmax()), sure=round(float(alike.max()), 6)))
    write_scores("untrained", part, answers)
    qwenClassifier.print_log(f"Untrained Qwen scored the {part} towns")
