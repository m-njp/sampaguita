"""Qwen3-0.6B context classifier with PEFT LoRA (neural environment, strictly offline)."""

import argparse
import hashlib
import json
import os
import random
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["USE_HUB_KERNELS"] = "NO"

import numpy as np  # noqa: E402
import torch  # noqa: E402

import sampaguita.model.trainingProgress as trainingProgress  # noqa: E402
from sampaguita.model.classNames import LABELS, NONE, SECTIONS  # noqa: E402

WEIGHTS = Path("artifacts/qwen3-0.6b")
MODEL = Path("artifacts/model")
ROWS = MODEL / "rows.jsonl"
REPORT = Path("results/dashboard/development/training.json")
SEED = 20261216
SPLITS = 5
MAX_LEN = 256
BATCH = 16
EPOCHS = 2
LEARNING_RATE = 2e-4
LR_HEAD = 1e-3
WARMUP = 30
LORA = dict(
    r=16,
    lora_alpha=32,
    lora_dropout=0.05,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
)
LORA_ROBUST = dict(
    r=8,
    lora_alpha=16,
    lora_dropout=0.10,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    layers_to_transform=list(range(18, 28)),
)
LORA_MULTITASK = dict(
    r=16,
    lora_alpha=32,
    lora_dropout=0.10,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    layers_to_transform=list(range(14, 28)),
)
FROZEN_LAYER = 17
FROZEN_LAYER_MT = 13
LEARNING_RATE_ROBUST = 1.5e-4
LR_HEAD_ROBUST = 5e-4
LABEL_SMOOTHING = 0.05
LABEL_SMOOTHING_MT = 0.03
SUPCON_WEIGHT = 0.15
SUPCON_TEMP = 0.10
SEC_LOSS_WEIGHT = 0.40
SEC_DROPOUT = 0.50
SYSTEM = (
    "You classify one row of a Philippine local government unit's face financial statement "
    "into a face-statement line."
)
INDEX = {label: position for position, label in enumerate(LABELS)}
SECTION_INDEX = {section: position for position, section in enumerate(SECTIONS)}


def verify_weights():
    source = json.loads((WEIGHTS / "source.json").read_text(encoding="utf8"))
    for name, want in source["files"].items():
        hasher = hashlib.sha256()
        with open(WEIGHTS / name, "rb") as weightStream:
            for chunk in iter(lambda: weightStream.read(1 << 22), b""):
                hasher.update(chunk)
        if hasher.hexdigest() != want:
            raise SystemExit(f"Pinned weight file changed: {name}")
    return source["revision"]


def seed_all(seed=SEED):
    random.seed(seed)
    np.random.seed(seed % (2**32))
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True


def tokenizer():
    from transformers import AutoTokenizer

    textTokenizer = AutoTokenizer.from_pretrained(WEIGHTS, local_files_only=True)
    textTokenizer.padding_side = "right"
    textTokenizer.truncation_side = "left"
    return textTokenizer


def text(textTokenizer, prompt):
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
    return textTokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
    )


def encode(textTokenizer, rows, vocab=None, maskMeta=False):
    from sampaguita.model.semanticAugmentation import mask_statement_and_section, repair_prompt

    prompts = [repair_prompt(row["prompt"], vocab) if vocab else row["prompt"] for row in rows]
    if maskMeta:
        prompts = [mask_statement_and_section(prompt) for prompt in prompts]
    out = textTokenizer([text(textTokenizer, prompt) for prompt in prompts], truncation=True, max_length=MAX_LEN)
    return out["input_ids"]


def mask(rows):
    allowedMask = torch.zeros(len(rows), len(LABELS), dtype=torch.bool)
    for position, row in enumerate(rows):
        for label in row["allowed"]:
            allowedMask[position, INDEX[label]] = True
    return allowedMask


def base_model(textTokenizer):
    from transformers import Qwen3ForSequenceClassification

    model = Qwen3ForSequenceClassification.from_pretrained(
        WEIGHTS, num_labels=len(LABELS), dtype=torch.bfloat16, local_files_only=True, use_kernels=False
    )
    model.config.pad_token_id = textTokenizer.pad_token_id
    model.config.use_cache = False
    return model


def _recipe_config(recipe):
    if recipe == "multitask":
        return LORA_MULTITASK
    return LORA_ROBUST if recipe == "robust" else LORA


def _model_frozen_layer(model):
    peftConfig = getattr(model, "peft_config", None)
    if peftConfig and "default" in peftConfig and peftConfig["default"].layers_to_transform:
        return min(peftConfig["default"].layers_to_transform) - 1
    return FROZEN_LAYER


def lora_model(textTokenizer, recipe="basic"):
    from peft import LoraConfig, TaskType, get_peft_model

    seed_all()
    model = base_model(textTokenizer)
    recipeConfig = _recipe_config(recipe)
    if recipe == "basic":
        model.activation_checkpointing_enable(activation_checkpointing_kwargs={"use_reentrant": False})
    config = LoraConfig(task_type=TaskType.SEQ_CLS, modules_to_save=["score"], **recipeConfig)
    model = get_peft_model(model, config)
    if recipe == "multitask":
        sectionHead = torch.nn.Linear(model.config.hidden_size, len(SECTIONS), dtype=torch.float32)
        torch.nn.init.normal_(sectionHead.weight, mean=0.0, std=0.02)
        torch.nn.init.zeros_(sectionHead.bias)
        model.section_head = sectionHead
    for parameter in model.parameters():
        if parameter.requires_grad:
            parameter.data = parameter.data.float()
    return model.cuda()


def load_fold(textTokenizer, fold, root=MODEL):
    from peft import PeftModel
    from safetensors.torch import load_file

    model = PeftModel.from_pretrained(base_model(textTokenizer), root / f"fold{fold}", is_trainable=False)
    sheetPath = root / f"fold{fold}" / "section_head.safetensors"
    if sheetPath.exists():
        tensors = load_file(sheetPath)
        sectionHead = torch.nn.Linear(model.config.hidden_size, len(SECTIONS), dtype=torch.float32)
        sectionHead.weight.data.copy_(tensors["weight"].float())
        sectionHead.bias.data.copy_(tensors["bias"].float())
        model.section_head = sectionHead
    return model.cuda().eval()


def batches(ids, size, shuffle, randomGenerator=None):
    order = list(range(len(ids)))
    if shuffle:
        randomGenerator.shuffle(order)
    chunk = size * 50
    out = []
    for chunkStart in range(0, len(order), chunk):
        part = sorted(order[chunkStart : chunkStart + chunk], key=lambda rowIndex: len(ids[rowIndex]))
        out += [part[position : position + size] for position in range(0, len(part), size)]
    if shuffle:
        randomGenerator.shuffle(out)
    return out


def collate_seqs(seqs, pad):
    width = max(len(sequence) for sequence in seqs)
    inputIds = torch.full((len(seqs), width), pad, dtype=torch.long)
    attentionMask = torch.zeros((len(seqs), width), dtype=torch.long)
    for position, sequence in enumerate(seqs):
        inputIds[position, : len(sequence)] = torch.tensor(sequence)
        attentionMask[position, : len(sequence)] = 1
    return inputIds.cuda(), attentionMask.cuda()


def collate(ids, batchIndices, pad):
    return collate_seqs([ids[rowIndex] for rowIndex in batchIndices], pad)


def masked(logits, allowedMask):
    return logits.float().masked_fill(~allowedMask, -1e4)


def masked_cross_entropy(logits, target, allowedMask, weight=None, labelSmoothing=0.0):
    maskedLogits = logits.float().masked_fill(~allowedMask, -1e9)
    logProbabilities = torch.nn.functional.log_softmax(maskedLogits, dim=-1)
    if labelSmoothing <= 0.0:
        negativeLogLikelihood = -logProbabilities.gather(1, target[:, None]).squeeze(1)
    else:
        allowedCount = allowedMask.float().sum(dim=-1, keepdim=True).clamp_min(1.0)
        smooth = allowedMask.float() * (labelSmoothing / allowedCount)
        smooth.scatter_add_(
            1,
            target[:, None],
            torch.full((len(target), 1), 1.0 - labelSmoothing, device=maskedLogits.device, dtype=maskedLogits.dtype),
        )
        negativeLogLikelihood = -(smooth * logProbabilities.masked_fill(~allowedMask, 0.0)).sum(dim=-1)
    if weight is not None:
        targetWeights = weight[target]
        return (negativeLogLikelihood * targetWeights).sum() / targetWeights.sum().clamp_min(1e-12)
    return negativeLogLikelihood.mean()


def weights(labels):
    counts = np.bincount(labels, minlength=len(LABELS)).astype(float)
    classWeights = np.zeros(len(LABELS))
    present = counts > 0
    classWeights[present] = np.sqrt(counts[present].sum() / (present.sum() * counts[present]))
    classWeights[present] /= classWeights[present].mean()
    return torch.tensor(classWeights, dtype=torch.float32).cuda()


def supcon_loss(hiddenStates, labelTensor, temp=SUPCON_TEMP):
    hiddenStates = torch.nn.functional.normalize(hiddenStates.float(), dim=-1)
    similarity = (hiddenStates @ hiddenStates.T) / temp
    identity = torch.eye(len(labelTensor), device=hiddenStates.device, dtype=torch.bool)
    similarity = similarity.masked_fill(identity, -1e9)
    positiveMask = (labelTensor[:, None] == labelTensor[None, :]) & ~identity
    hasPosition = positiveMask.any(dim=1)
    if not hasPosition.any():
        return hiddenStates.new_tensor(0.0)
    logProbability = similarity - torch.logsumexp(similarity, dim=1, keepdim=True)
    meanPosition = (logProbability * positiveMask.float()).sum(dim=1)[hasPosition] / positiveMask.float().sum(dim=1)[hasPosition]
    return -meanPosition.mean()


def _score_module(model):
    score = model.base_model.model.score if hasattr(model, "base_model") else model.score
    target = getattr(score, "modules_to_save", None)
    return target["default"] if target is not None else score


def _frozen_layer_module(model, layerIndex=FROZEN_LAYER):
    core = model.base_model.model.model if hasattr(model, "base_model") else model.model
    return core.layers[layerIndex]


def train_fold(textTokenizer, rows, fold, printLog, recipe="basic", progressPath=None):
    from sampaguita.model.semanticAugmentation import augment_fold, build_vocab

    isRobust = recipe in ("robust", "multitask")
    isMultitask = recipe == "multitask"
    rawTrain = [row for row in rows if row["label"] and row["fold"] != fold]
    for row in rawTrain:
        if row["label"] not in row["allowed"]:
            raise ValueError(f"Label outside the structurally allowed classes: {row['id']}")
    vocab = build_vocab(rawTrain) if isRobust else None
    train = (
        augment_fold(
            rawTrain,
            vocab,
            SEED + fold,
            splitCopies=1 if isMultitask else 0,
            includeHardNegatives=isMultitask,
        )
        if isRobust
        else rawTrain
    )
    ids = encode(textTokenizer, train)
    idsMasked = encode(textTokenizer, train, maskMeta=True) if isMultitask else None
    labelTensor = torch.tensor([INDEX[row["label"]] for row in train])
    sectionTargets = (
        torch.tensor(
            [
                SECTION_INDEX[row["section"]]
                if row.get("sec_valid", True) and row.get("section") in SECTION_INDEX
                else -1
                for row in train
            ]
        )
        if isMultitask
        else None
    )
    allowedMask = mask(train)
    model = lora_model(textTokenizer, recipe=recipe)
    head = [
        parameter
        for parameterName, parameter in model.named_parameters()
        if parameter.requires_grad and ("score" in parameterName or "section_head" in parameterName)
    ]
    lora = [
        parameter
        for parameterName, parameter in model.named_parameters()
        if parameter.requires_grad and "score" not in parameterName and "section_head" not in parameterName
    ]
    learningRate = LEARNING_RATE_ROBUST if isRobust else LEARNING_RATE
    learningRateHead = LR_HEAD_ROBUST if isRobust else LR_HEAD
    weightDecay = 0.05 if isRobust else 0.01
    smooth = LABEL_SMOOTHING_MT if isMultitask else (LABEL_SMOOTHING if isRobust else 0.0)
    optimizer = torch.optim.AdamW([dict(params=lora, lr=learningRate), dict(params=head, lr=learningRateHead)], weight_decay=weightDecay)
    randomGenerator = random.Random(SEED + fold)
    plan = [batch for _ in range(EPOCHS) for batch in batches(ids, BATCH, True, randomGenerator)]
    total = len(plan)
    warmup = 50 if isRobust else WARMUP

    def factor(step):
        if step < warmup:
            return (step + 1) / warmup
        return max(0.0, (total - step) / max(1, total - warmup))

    sched = torch.optim.lr_scheduler.LambdaLR(optimizer, factor)
    classWeights = weights(labelTensor.numpy())
    grab = {}
    hook = (
        _score_module(model).register_forward_hook(lambda module, inputs, out: grab.__setitem__("h", inputs[0]))
        if isRobust
        else None
    )
    model.train()
    torch.cuda.reset_peak_memory_stats()
    done, secondsBefore, peakBefore, curve, run = 0, 0.0, 0.0, [], []
    progress = None
    if progressPath is not None:
        identity = trainingProgress.fingerprint(
            seed=SEED, fold=fold, recipe=recipe, lora=_recipe_config(recipe), batch=BATCH, epochs=EPOCHS,
            rates=[learningRate, learningRateHead, weightDecay, smooth, warmup], ids=ids, idsMasked=idsMasked,
            labels=labelTensor.tolist(), sections=sectionTargets.tolist() if isMultitask else None, allowed=allowedMask.long().tolist(),
        )  # fmt: skip
        progress = trainingProgress.Progress(progressPath, model, optimizer, sched, randomGenerator, identity)
        if progressPath.exists():
            counts = progress.load()
            done, secondsBefore, peakBefore = counts["done"], counts["seconds"], counts["peak"]
            curve, run = counts["curve"], counts["run"]
            printLog(f"fold {fold} goes on after step {done}/{total}")
    startTime = time.perf_counter() - secondsBefore
    try:
        for step, batchIndices in enumerate(plan[done:], done):
            if isMultitask:
                drop = [randomGenerator.random() < SEC_DROPOUT for _ in batchIndices]
                inputIds, attentionMask = collate_seqs(
                    [idsMasked[rowIndex] if dropped else ids[rowIndex] for rowIndex, dropped in zip(batchIndices, drop, strict=True)],
                    textTokenizer.pad_token_id,
                )
            else:
                inputIds, attentionMask = collate(ids, batchIndices, textTokenizer.pad_token_id)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                logits = model(input_ids=inputIds).logits
            batchLabels = labelTensor[batchIndices].cuda()
            crossEntropy = masked_cross_entropy(logits, batchLabels, allowedMask[batchIndices].cuda(), weight=classWeights, labelSmoothing=smooth)
            if isRobust:
                last = attentionMask.sum(-1) - 1
                lastHidden = grab["h"][torch.arange(len(batchIndices), device=inputIds.device), last]
                loss = crossEntropy + SUPCON_WEIGHT * supcon_loss(lastHidden, batchLabels)
                if isMultitask:
                    dropTensor = torch.tensor(drop, device=inputIds.device, dtype=torch.bool)
                    batchSectionTargets = sectionTargets[batchIndices].cuda()
                    sectionMask = dropTensor & (batchSectionTargets >= 0)
                    if sectionMask.any():
                        sectionLogits = model.section_head(lastHidden[sectionMask].float())
                        loss = loss + SEC_LOSS_WEIGHT * torch.nn.functional.cross_entropy(
                            sectionLogits, batchSectionTargets[sectionMask]
                        )
            else:
                loss = crossEntropy
            loss.backward()
            torch.nn.utils.clip_grad_norm_(lora + head, 1.0)
            optimizer.step()
            sched.step()
            optimizer.zero_grad(set_to_none=True)
            run.append(float(loss.detach()))
            if (step + 1) % 25 == 0 or step + 1 == total:
                curve.append(dict(step=step + 1, loss=round(sum(run) / len(run), 5)))
                printLog(
                    f"fold {fold} step {step + 1}/{total} loss {curve[-1]['loss']:.4f} "
                    f"{time.perf_counter() - startTime:.0f}s peak {torch.cuda.max_memory_allocated() / 1e9:.2f} GB"
                )
                run = []
            if progress and ((step + 1) % trainingProgress.SAVE_EVERY == 0 or step + 1 == total):
                progress.save(
                    done=step + 1, seconds=time.perf_counter() - startTime, curve=curve, run=run,
                    peak=max(peakBefore, torch.cuda.max_memory_allocated() / 1e9),
                )  # fmt: skip
    finally:
        if hook is not None:
            hook.remove()
    info = dict(
        fold=fold,
        recipe=recipe,
        raw_rows=len(rawTrain),
        rows=len(train),
        augmented_rows=len(train) - len(rawTrain),
        vocab_size=len(vocab) if vocab else 0,
        steps=total,
        epochs=EPOCHS,
        batch=BATCH,
        seconds=round(time.perf_counter() - startTime, 1),
        peak_vram_gb=round(max(peakBefore, torch.cuda.max_memory_allocated() / 1e9), 3),
        class_weights={label: round(float(weight), 4) for label, weight in zip(LABELS, classWeights.tolist(), strict=True)},
        loss=curve,
    )
    return model, info, vocab


@torch.no_grad()
def infer(model, textTokenizer, rows, size=32, vocab=None, returnBase=False, returnSection=False, maskMeta=False):
    ids = encode(textTokenizer, rows, vocab=vocab, maskMeta=maskMeta)
    grab = {}
    hook = _score_module(model).register_forward_hook(
        lambda module, inputs, out: grab.__setitem__("h", inputs[0])
    )
    baseHook = None
    if returnBase:
        baseHook = _frozen_layer_module(model, _model_frozen_layer(model)).register_forward_hook(
            lambda module, inputs, out: grab.__setitem__("b", out[0] if isinstance(out, tuple) else out)
        )
    sectionHead = getattr(model, "section_head", None) if returnSection else None
    logits = np.zeros((len(rows), len(LABELS)), dtype=np.float32)
    sectionLogits = np.zeros((len(rows), len(SECTIONS)), dtype=np.float32) if sectionHead is not None else None
    embeddings = np.zeros((len(rows), model.config.hidden_size), dtype=np.float32)
    baseEmbedding = np.zeros((len(rows), model.config.hidden_size), dtype=np.float32) if returnBase else None
    model.eval()
    try:
        for batchIndices in batches(ids, size, False):
            inputIds, attentionMask = collate(ids, batchIndices, textTokenizer.pad_token_id)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                out = model(input_ids=inputIds, attention_mask=attentionMask).logits
            last = attentionMask.sum(-1) - 1
            rowIndices = torch.arange(len(batchIndices), device=inputIds.device)
            hiddenStates = grab["h"][rowIndices, last].float()
            logitBatch = out.float()
            if logitBatch.dim() == 3:
                logitBatch = logitBatch[rowIndices, last]
            logits[batchIndices] = logitBatch.cpu().numpy()
            embeddings[batchIndices] = hiddenStates.cpu().numpy()
            if sectionHead is not None:
                sectionLogits[batchIndices] = sectionHead(hiddenStates).cpu().numpy()
            if returnBase:
                baseHidden = grab["b"].float()
                maskWeights = attentionMask.unsqueeze(-1).float()
                pooled = (baseHidden * maskWeights).sum(dim=1) / maskWeights.sum(dim=1).clamp_min(1.0)
                pooled = torch.nn.functional.normalize(pooled, dim=-1)
                baseEmbedding[batchIndices] = pooled.cpu().numpy()
    finally:
        hook.remove()
        if baseHook is not None:
            baseHook.remove()
    if returnSection:
        return (logits, sectionLogits, embeddings, baseEmbedding) if returnBase else (logits, sectionLogits, embeddings)
    if returnBase:
        return logits, embeddings, baseEmbedding
    return logits, embeddings


def base_centroids(baseEmbedding, labels):
    embeddings = torch.tensor(baseEmbedding, dtype=torch.float64)
    labelTensor = torch.tensor(labels)
    means = torch.full((len(LABELS), embeddings.shape[1]), float("nan"), dtype=torch.float64)
    for labelIndex in range(len(LABELS)):
        selected = embeddings[labelTensor == labelIndex]
        if len(selected) >= 2:
            mean = selected.mean(0)
            means[labelIndex] = mean / mean.norm().clamp_min(1e-12)
    return means


def base_cosine_distance(baseEmbedding, means):
    embeddings = torch.tensor(baseEmbedding, dtype=torch.float64)
    embeddings = embeddings / embeddings.norm(dim=1, keepdim=True).clamp_min(1e-12)
    present = ~torch.isnan(means[:, 0])
    cents = means[present]
    similarity = embeddings @ cents.T
    return (1.0 - similarity.max(dim=1).values).numpy()


def gaussian(embeddings, labels):
    embeddingTensor = torch.tensor(embeddings, dtype=torch.float64)
    labelTensor = torch.tensor(labels)
    means = torch.full((len(LABELS), embeddingTensor.shape[1]), float("nan"), dtype=torch.float64)
    centred = []
    for labelIndex in range(len(LABELS)):
        selected = embeddingTensor[labelTensor == labelIndex]
        if len(selected) >= 2:
            means[labelIndex] = selected.mean(0)
            centred.append(selected - means[labelIndex])
    centredAll = torch.cat(centred)
    covariance = centredAll.T @ centredAll / len(centredAll)
    covariance += torch.eye(covariance.shape[0], dtype=torch.float64) * 1e-3 * covariance.diagonal().mean()
    return means, torch.linalg.inv(covariance)


def mahalanobis(embeddings, means, precision):
    embeddingTensor = torch.tensor(embeddings, dtype=torch.float64)
    present = ~torch.isnan(means[:, 0])
    best = torch.full((len(embeddingTensor),), float("inf"), dtype=torch.float64)
    for labelIndex in torch.nonzero(present).flatten().tolist():
        difference = embeddingTensor - means[labelIndex]
        best = torch.minimum(best, ((difference @ precision) * difference).sum(1))
    return best.numpy()


def save_fold(model, fold, means, precision, root=MODEL, baseMeans=None, vocab=None):
    from peft import get_peft_model_state_dict
    from safetensors.torch import save_file

    out = root / f"fold{fold}"
    out.mkdir(parents=True, exist_ok=True)
    state = {
        parameterName: tensor.detach().to(torch.bfloat16).cpu().contiguous()
        for parameterName, tensor in get_peft_model_state_dict(model).items()
    }
    save_file(state, out / "adapter_model.safetensors", metadata=dict(format="pt"))
    model.peft_config["default"].save_pretrained(out)
    outOfDistributionTensors = dict(means=means.float().contiguous(), precision=precision.float().contiguous())
    if baseMeans is not None:
        outOfDistributionTensors["base_means"] = baseMeans.float().contiguous()
    save_file(outOfDistributionTensors, out / "ood.safetensors", metadata=dict(format="pt"))
    if vocab is not None:
        (out / "vocab.json").write_text(json.dumps(sorted(vocab)), encoding="ascii")
    sectionHead = getattr(model, "section_head", None)
    if sectionHead is not None:
        save_file(
            dict(
                weight=sectionHead.weight.detach().float().cpu().contiguous(),
                bias=sectionHead.bias.detach().float().cpu().contiguous(),
            ),
            out / "section_head.safetensors",
            metadata=dict(format="pt"),
        )


def load_out_of_distribution(fold, root=MODEL):
    from safetensors.torch import load_file

    tensors = load_file(root / f"fold{fold}" / "ood.safetensors")
    baseMeans = tensors["base_means"].double() if "base_means" in tensors else None
    return tensors["means"].double(), tensors["precision"].double(), baseMeans


def load_vocab(fold, root=MODEL):
    path = root / f"fold{fold}" / "vocab.json"
    return set(json.loads(path.read_text(encoding="ascii"))) if path.exists() else None


def read(path):
    with open(path, encoding="utf8") as fileStream:
        return [json.loads(line) for line in fileStream]


def print_log(message):
    print(message, flush=True)


def train(folds, rowsPath=ROWS, root=MODEL, reportPath=REPORT, recipe="basic", resume=False):
    if not resume:
        trainingProgress.check_free(root, folds)
    revision = verify_weights()
    textTokenizer = tokenizer()
    rows = read(rowsPath)
    report = json.loads(reportPath.read_text(encoding="utf8")) if reportPath.exists() else {}
    isRobust = recipe in ("robust", "multitask")
    isMultitask = recipe == "multitask"
    recipeConfig = _recipe_config(recipe)
    report |= dict(
        revision=revision,
        recipe=recipe,
        seed=SEED,
        max_len=MAX_LEN,
        lora=recipeConfig,
        lr=LEARNING_RATE_ROBUST if isRobust else LEARNING_RATE,
        lr_head=LR_HEAD_ROBUST if isRobust else LR_HEAD,
        label_smoothing=LABEL_SMOOTHING_MT if isMultitask else (LABEL_SMOOTHING if isRobust else 0.0),
        supcon_weight=SUPCON_WEIGHT if isRobust else 0.0,
        sec_loss_weight=SEC_LOSS_WEIGHT if isMultitask else 0.0,
        sec_dropout=SEC_DROPOUT if isMultitask else 0.0,
        frozen_layer=FROZEN_LAYER_MT if isMultitask else (FROZEN_LAYER if isRobust else None),
        warmup=50 if isRobust else WARMUP,
        labels=list(LABELS),
        sections=list(SECTIONS) if isMultitask else [],
    )
    report.setdefault("folds", {})
    for fold in folds:
        if trainingProgress.is_finished(root, fold, report):
            print_log(f"fold {fold} is finished already")
            continue
        progressPath = trainingProgress.place(root, fold)
        model, info, vocab = train_fold(textTokenizer, rows, fold, print_log, recipe=recipe, progressPath=progressPath)
        torch.cuda.reset_peak_memory_stats()
        startTime = time.perf_counter()
        trained = [row for row in rows if row["label"] and row["fold"] != fold]
        _, trainEmbeddings, baseTrain = infer(model, textTokenizer, trained, vocab=vocab, returnBase=True)
        trainLabels = [INDEX[row["label"]] for row in trained]
        means, precision = gaussian(trainEmbeddings, trainLabels)
        baseMeans = base_centroids(baseTrain, trainLabels)
        held = [row for row in rows if row["fold"] == fold]
        if isMultitask:
            logits, sectionLogits, trainEmbeddings, baseTestEmbeddings = infer(
                model, textTokenizer, held, vocab=vocab, returnBase=True, returnSection=True
            )
            maskedLogits, maskedSectionLogits, maskedEmbeddings, maskedBaseTestEmbeddings = infer(
                model, textTokenizer, held, vocab=vocab, returnBase=True, returnSection=True, maskMeta=True
            )
        else:
            logits, trainEmbeddings, baseTestEmbeddings = infer(model, textTokenizer, held, vocab=vocab, returnBase=True)
            sectionLogits = None
        maha = mahalanobis(trainEmbeddings, means, precision)
        baseCosine = base_cosine_distance(baseTestEmbeddings, baseMeans)
        info["inference_seconds"] = round(time.perf_counter() - startTime, 1)
        info["inference_rows"] = len(trained) + len(held) * (2 if isMultitask else 1)
        info["peak_vram_inference_gb"] = round(torch.cuda.max_memory_allocated() / 1e9, 3)
        save_fold(model, fold, means, precision, root, baseMeans=baseMeans, vocab=vocab)
        outOfFoldPayload = dict(
            ids=np.array([row["id"] for row in held]),
            logits=logits,
            maha=maha,
            base_cos=baseCosine,
        )
        if sectionLogits is not None:
            outOfFoldPayload["sec_logits"] = sectionLogits
        np.savez(root / f"oof{fold}.npz", **outOfFoldPayload)
        if isMultitask:
            np.savez(
                root / f"oof_sec{fold}.npz",
                ids=np.array([row["id"] for row in held]),
                logits=maskedLogits,
                sec_logits=maskedSectionLogits,
                maha=mahalanobis(maskedEmbeddings, means, precision),
                base_cos=base_cosine_distance(maskedBaseTestEmbeddings, baseMeans),
            )
        report["folds"][str(fold)] = info
        reportPath.parent.mkdir(parents=True, exist_ok=True)
        reportPath.write_text(
            json.dumps(report, indent=1, sort_keys=True), encoding="utf8", newline="\n"
        )
        progressPath.unlink()
        print_log(f"fold {fold} done: {info['seconds']}s train, {info['inference_seconds']}s inference")
        del model
        torch.cuda.empty_cache()


def score(path, out, allFolds, root=MODEL, maskMeta=False):
    verify_weights()
    textTokenizer = tokenizer()
    rows = read(path)
    count = len(rows)
    logits = np.full((SPLITS, count, len(LABELS)), np.nan, dtype=np.float32)
    sectionLogits = np.full((SPLITS, count, len(SECTIONS)), np.nan, dtype=np.float32)
    maha = np.full((SPLITS, count), np.nan, dtype=np.float64)
    baseCosine = np.full((SPLITS, count), np.nan, dtype=np.float64)
    hasBase, hasSection = False, False
    torch.cuda.reset_peak_memory_stats()
    startTime = time.perf_counter()
    for fold in range(SPLITS):
        rowIndices = [position for position, row in enumerate(rows) if allFolds or row.get("fold") == fold]
        if not rowIndices:
            continue
        model = load_fold(textTokenizer, fold, root)
        vocab = load_vocab(fold, root)
        means, precision, baseMeans = load_out_of_distribution(fold, root)
        sub = [rows[rowIndex] for rowIndex in rowIndices]
        wantSection = hasattr(model, "section_head")
        if baseMeans is not None:
            hasBase = True
            if wantSection:
                hasSection = True
                foldLogits, foldSectionLogits, embeddings, baseEmbeddings = infer(
                    model, textTokenizer, sub, vocab=vocab, returnBase=True, returnSection=True, maskMeta=maskMeta
                )
                sectionLogits[fold, rowIndices] = foldSectionLogits
            else:
                foldLogits, embeddings, baseEmbeddings = infer(
                    model, textTokenizer, sub, vocab=vocab, returnBase=True, maskMeta=maskMeta
                )
            baseCosine[fold, rowIndices] = base_cosine_distance(baseEmbeddings, baseMeans)
        else:
            if wantSection:
                hasSection = True
                foldLogits, foldSectionLogits, embeddings = infer(model, textTokenizer, sub, vocab=vocab, returnSection=True, maskMeta=maskMeta)
                sectionLogits[fold, rowIndices] = foldSectionLogits
            else:
                foldLogits, embeddings = infer(model, textTokenizer, sub, vocab=vocab, maskMeta=maskMeta)
        logits[fold, rowIndices] = foldLogits
        maha[fold, rowIndices] = mahalanobis(embeddings, means, precision)
        del model
        torch.cuda.empty_cache()
    payload = dict(ids=np.array([row["id"] for row in rows]), logits=logits, maha=maha)
    if hasBase:
        payload["base_cos"] = baseCosine
    if hasSection:
        payload["sec_logits"] = sectionLogits
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(out, **payload)
    seconds = time.perf_counter() - startTime
    print_log(
        json.dumps(
            dict(
                rows=count,
                seconds=round(seconds, 1),
                peak_vram_gb=round(torch.cuda.max_memory_allocated() / 1e9, 3),
            )
        )
    )


def smoke(recipe="basic", rowsPath=ROWS):
    revision = verify_weights()
    textTokenizer = tokenizer()
    allRows = read(rowsPath)
    rows = [row for row in allRows if row["label"] and row["pool"] == "cagayan"][:64]
    lengths = [len(tokenIds) for tokenIds in encode(textTokenizer, allRows)]
    isMultitask = recipe == "multitask"
    torch.cuda.reset_peak_memory_stats()
    model = lora_model(textTokenizer, recipe=recipe)
    trainable = sum(parameter.numel() for parameter in model.parameters() if parameter.requires_grad)
    ids = encode(textTokenizer, rows)
    idsMasked = encode(textTokenizer, rows, maskMeta=True) if isMultitask else None
    labelTensor = torch.tensor([INDEX[row["label"]] for row in rows]).cuda()
    sectionTargets = (
        torch.tensor(
            [SECTION_INDEX[row["section"]] if row.get("section") in SECTION_INDEX else -1 for row in rows]
        ).cuda()
        if isMultitask
        else None
    )
    allowedMask = mask(rows).cuda()
    optimizer = torch.optim.AdamW([parameter for parameter in model.parameters() if parameter.requires_grad], lr=LEARNING_RATE)
    grab = {}
    hook = (
        _score_module(model).register_forward_hook(lambda module, inputs, out: grab.__setitem__("h", inputs[0]))
        if isMultitask
        else None
    )
    model.train()
    losses = []
    sectionGradOk = False
    try:
        for stepNumber, batchIndices in enumerate(batches(ids, BATCH, False)[:4]):
            if isMultitask:
                drop = [(position + stepNumber) % 2 == 0 for position in range(len(batchIndices))]
                inputIds, attentionMask = collate_seqs(
                    [idsMasked[rowIndex] if dropped else ids[rowIndex] for rowIndex, dropped in zip(batchIndices, drop, strict=True)],
                    textTokenizer.pad_token_id,
                )
            else:
                inputIds, attentionMask = collate(ids, batchIndices, textTokenizer.pad_token_id)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                logits = model(input_ids=inputIds, attention_mask=attentionMask).logits
            smooth = LABEL_SMOOTHING_MT if isMultitask else (LABEL_SMOOTHING if recipe == "robust" else 0.0)
            loss = masked_cross_entropy(logits, labelTensor[batchIndices], allowedMask[batchIndices], labelSmoothing=smooth)
            if isMultitask:
                last = attentionMask.sum(-1) - 1
                lastHidden = grab["h"][torch.arange(len(batchIndices), device=inputIds.device), last]
                loss = loss + SUPCON_WEIGHT * supcon_loss(lastHidden, labelTensor[batchIndices])
                dropTensor = torch.tensor(drop, device=inputIds.device, dtype=torch.bool)
                sectionMask = dropTensor & (sectionTargets[batchIndices] >= 0)
                if sectionMask.any():
                    sectionLogits = model.section_head(lastHidden[sectionMask].float())
                    loss = loss + SEC_LOSS_WEIGHT * torch.nn.functional.cross_entropy(
                        sectionLogits, sectionTargets[batchIndices][sectionMask]
                    )
            loss.backward()
            if isMultitask and model.section_head.weight.grad is not None:
                sectionGradOk = float(model.section_head.weight.grad.abs().sum()) > 0.0
            optimizer.step()
            optimizer.zero_grad(set_to_none=True)
            losses.append(round(float(loss.detach()), 4))
    finally:
        if hook is not None:
            hook.remove()
    if isMultitask:
        firstLogits, firstSections, firstEmbeddings, firstBase = infer(model, textTokenizer, rows[:16], returnBase=True, returnSection=True)
        secondLogits, secondSections, secondEmbeddings, secondBase = infer(model, textTokenizer, rows[:16], returnBase=True, returnSection=True)
        repeatable = bool(
            np.array_equal(firstLogits, secondLogits)
            and np.array_equal(firstSections, secondSections)
            and np.array_equal(firstEmbeddings, secondEmbeddings)
            and np.array_equal(firstBase, secondBase)
        )
    else:
        firstLogits, firstEmbeddings, firstBase = infer(model, textTokenizer, rows[:16], returnBase=True)
        secondLogits, secondEmbeddings, secondBase = infer(model, textTokenizer, rows[:16], returnBase=True)
        repeatable = bool(np.array_equal(firstLogits, secondLogits) and np.array_equal(firstEmbeddings, secondEmbeddings) and np.array_equal(firstBase, secondBase))
    result = dict(
        revision=revision,
        recipe=recipe,
        offline=os.environ.get("HF_HUB_OFFLINE") == "1",
        trainable_parameters=trainable,
        section_head_grad=sectionGradOk if isMultitask else None,
        frozen_layer=_model_frozen_layer(model),
        losses=losses,
        repeatable=repeatable,
        tokens=dict(
            max=max(lengths),
            mean=round(sum(lengths) / len(lengths), 1),
            over_limit=sum(tokenCount >= MAX_LEN for tokenCount in lengths),
        ),
        peak_vram_gb=round(torch.cuda.max_memory_allocated() / 1e9, 3),
        none_index=INDEX[NONE],
    )
    print(json.dumps(result, indent=1))
    return result


def main(arguments=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--train", action="store_true")
    mode.add_argument("--score", type=Path)
    parser.add_argument("--fold", type=int, action="append")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--all-folds", action="store_true")
    parser.add_argument("--mask-meta", action="store_true")
    parser.add_argument("--rows", type=Path, default=ROWS)
    parser.add_argument("--tag", default="", help="train or score the model set in artifacts/model/TAG")
    parser.add_argument("--recipe", choices=("basic", "robust", "multitask"), default="robust")
    parser.add_argument("--resume", action="store_true", help="go on with a training that was stopped, and skip its finished folds")
    args = parser.parse_args(arguments)
    if not torch.cuda.is_available():
        raise SystemExit("A CUDA GPU is required")
    if args.smoke:
        smoke(recipe=args.recipe, rowsPath=args.rows)
    elif args.train:
        root = MODEL / args.tag if args.tag else MODEL
        report = REPORT.with_name(f"training_{args.tag}.json") if args.tag else REPORT
        train(
            args.fold if args.fold is not None else range(SPLITS),
            args.rows,
            root,
            report,
            recipe=args.recipe,
            resume=args.resume,
        )
    else:
        score(
            args.score,
            args.out,
            args.all_folds,
            MODEL / args.tag if args.tag else MODEL,
            maskMeta=args.mask_meta,
        )
