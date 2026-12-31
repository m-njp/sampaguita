"""Training views that teach meaning instead of spelling: glosses, typos, wrapped captions and opposites."""

import random
import re
from collections import defaultdict

from sampaguita.model.classNames import EXPANDED, NONE

ACCOUNTS = (
    "assets",
    "liabilities",
    "current_assets",
    "noncurrent_assets",
    "current_liabilities",
    "noncurrent_liabilities",
    "equity",
    "revenue",
    "expense",
    "due_from_funds",
    "due_to_funds",
    "transfer_in",
    "transfer_out",
    "subsidy_in",
    "subsidy_out",
    "drrmf_sender",
    "drrmf_closing",
    "receivable",
    "payable",
    "cash_inflow",
    "cash_outflow",
    "cash",
    "inventories",
    "ppe",
    "trust_liabilities",
    "surplus",
    "personnel",
    "mooe",
    "tax",
    "nontax",
    "financial_expenses",
    "noncash_expenses",
)
OPPOSITES = (
    ("due_from_funds", "due_to_funds"),
    ("transfer_in", "transfer_out"),
    ("subsidy_in", "subsidy_out"),
    ("cash_inflow", "cash_outflow"),
    ("receivable", "payable"),
    ("current_assets", "noncurrent_assets"),
    ("current_liabilities", "noncurrent_liabilities"),
    ("assets", "liabilities"),
    ("revenue", "expense"),
    ("drrmf_sender", "drrmf_closing"),
    ("tax", "nontax"),
)
GLOSSES = (
    "assets in all|resources owned|assets grand total",
    "liabilities in all|debt and obligations|liabilities grand total",
    "current assets|short term assets|current resources",
    "non current assets|long term assets|noncurrent resources",
    "current liabilities|short term liabilities|current debt",
    "non current liabilities|long term obligations|noncurrent debt",
    "net assets|equity of government|equity balance",
    "revenues|income received|revenue collections and receipts",
    "operating costs|expenses incurred|expenditure",
    "due from funds|interfund receivables|amounts due from other local funds",
    "due to funds|interfund payables|amounts due to other local funds",
    "transfers from|transfer assistance and subsidies received|incoming transfers",
    "transfers to|transfer assistance and subsidies paid|outgoing transfers",
    "subsidy received from other fund|incoming subsidies|subsidy from funds",
    "subsidy given to other fund|outgoing subsidies|subsidy to funds",
    "unused disaster funds transferred to trust|transfer of unused drrmf|unexpended disaster risk reduction allocation remitted",
    "disaster risk trust balance|drrmf trust fund closing balance|local disaster fund trust liability",
    "trade receivables|account receivable|customer debts receivable",
    "trade payables|account payable|vendor bills payable",
    "cash received|incoming cash flow|cash receipts",
    "cash paid|outgoing cash flow|cash disbursements",
    "cash equivalents|cash on hand and in bank|cash balance",
    "stocks and inventories|inventory|inventory on hand",
    "property plant equipment|fixed assets|PPE",
    "trust liability|funds held in trust|liabilities held in trust",
    "net surplus or deficit|surplus deficit|period surplus",
    "personnel costs|personal service expenditures|employee services",
    "maintenance and operating costs|other operating and maintenance expenses|MOOE",
    "tax income|revenues from taxes|tax collections",
    "non tax income|non tax collections|nontax revenues",
    "finance charges|financial costs|financial expense",
    "noncash costs|non cash expense|expenses other than cash",
)
GLOSSES_BY_CLASS = dict(zip(ACCOUNTS, GLOSSES, strict=True))
PROTECTED = frozenset(
    {"current", "noncurrent", "without", "before", "after", "from", "to", "inflow", "outflow"}
)
FLIP = {"to": "from", "from": "to", "inflow": "outflow", "outflow": "inflow"}
DIRECTIONAL_EXPANDED = (("transfer_in", "transfer_out"),)
CONTEXT_TEMPLATES = (
    "Annual {}",
    "{} in pesos",
    "Ledger - {}",
    "{} (current year)",
    "General ledger account {}",
    "{} comparative",
    "Schedule of {}",
    "Net: {}",
)
ROW_LINE = re.compile(r"(?m)^Row: (.*)$")
ABOVE_LINE = re.compile(r"(?m)^Above: (.*)$")
BELOW_LINE = re.compile(r"(?m)^Below: (.*)$")
STATEMENT_LINE = re.compile(r"(?m)^Statement: .*$")
SECTION_LINE = re.compile(r"(?m)^Section: .*$")
BEGINNING_NEGATIVES = (
    "Government Equity - Beg.",
    "Government Equity, Beginning",
    "Net Assets/Equity - Beg.",
    "Beginning Balance",
    "Balance at Beginning of Period",
)


def repair(text, vocab):

    def repair_word(wordMatch):
        word = wordMatch[0].lower()
        if word in vocab:
            return word
        near = {word[:position] + word[position + 1] + word[position] + word[position + 2 :] for position in range(1, len(word) - 2)}
        valid = near & vocab
        return next(iter(valid)) if len(valid) == 1 else word

    return re.sub("[A-Za-z]{4,}", repair_word, text)


def corrupt(text, randomGenerator, rate=0.25):
    if randomGenerator.random() >= rate:
        return text
    words = text.split()
    long = [position for position, word in enumerate(words) if len(word) >= 6 and word.isalpha() and word.lower() not in PROTECTED]
    if not long:
        return text
    wordPosition = randomGenerator.choice(long)
    word = words[wordPosition]
    characterPosition = randomGenerator.randrange(1, len(word) - 2)
    mode = randomGenerator.randrange(3)
    if mode == 0:
        words[wordPosition] = word[:characterPosition] + word[characterPosition + 1] + word[characterPosition] + word[characterPosition + 2 :]
    elif mode == 1:
        words[wordPosition] = word[:4] + "."
    else:
        words.insert(wordPosition, word)
    return " ".join(words)


def decorate(text, randomGenerator):
    return randomGenerator.choice(
        (
            "{}",
            "{}",
            "Total {}",
            "{} - total",
            "Combined {}",
            "{} ({})".format("{}", randomGenerator.randrange(100, 999)),
            "Summary of {}",
            "{} for the year",
            "All {}",
        )
    ).format(text)


def extract_row_caption(prompt):
    captionMatch = ROW_LINE.search(prompt)
    return captionMatch.group(1) if captionMatch else ""


def replace_row_caption(prompt, caption):
    clean = " ".join(caption.split()) or "(no caption)"
    return ROW_LINE.sub(lambda _: f"Row: {clean}", prompt, count=1)


def build_vocab(trainRows):
    words = set()
    for trainRow in trainRows:
        caption = extract_row_caption(trainRow["prompt"]) or trainRow.get("caption") or ""
        words.update(re.findall(r"[a-z]+", caption.lower()))
    for block in GLOSSES:
        words.update(re.findall(r"[a-z]+", block.lower()))
    return words


def repair_caption(text, vocab):
    if not text or not vocab:
        return text
    fixed = repair(text, vocab)
    originalTokens = text.split()
    fixTokens = fixed.split()
    if len(originalTokens) != len(fixTokens):
        return fixed
    out = []
    for originalToken, fixedToken in zip(originalTokens, fixTokens, strict=True):
        if originalToken.lower() == fixedToken.lower():
            out.append(originalToken)
        elif originalToken.isupper():
            out.append(fixedToken.upper())
        elif originalToken[:1].isupper():
            out.append(fixedToken[:1].upper() + fixedToken[1:])
        else:
            out.append(fixedToken)
    return " ".join(out)


def mask_statement_and_section(prompt):
    out = STATEMENT_LINE.sub("Statement: unknown", prompt, count=1)
    return SECTION_LINE.sub("Section: unknown", out, count=1)


def _repair_neighbor_line(lineText, vocab):
    if "[text-only]" not in lineText:
        return lineText
    parts = [part.strip() for part in lineText.split(" | ")]
    fixed = []
    for part in parts:
        if part.endswith(" [text-only]"):
            core = part[: -len(" [text-only]")]
            fixed.append(f"{repair_caption(core, vocab)} [text-only]")
        else:
            fixed.append(part)
    return " | ".join(fixed)


def repair_prompt(prompt, vocab):
    if not vocab:
        return prompt
    out = prompt
    caption = extract_row_caption(out)
    if caption:
        fixed = repair_caption(caption, vocab)
        if fixed != caption:
            out = replace_row_caption(out, fixed)
    for linePattern, prefix in ((ABOVE_LINE, "Above: "), (BELOW_LINE, "Below: ")):
        lineMatch = linePattern.search(out)
        if lineMatch and "[text-only]" in lineMatch.group(1):
            repaired = _repair_neighbor_line(lineMatch.group(1), vocab)
            if repaired != lineMatch.group(1):
                out = linePattern.sub(lambda _: prefix + repaired, out, count=1)
    return out


def split_row_prompt(prompt, randomGenerator, mode=None, corruptRate=0.25, previousPair=None):
    caption = extract_row_caption(prompt)
    words = caption.split()
    if len(words) < 2:
        return None
    mode = mode or randomGenerator.choice(("forward", "trailing"))
    splitAt = randomGenerator.randrange(1, len(words))
    head = " ".join(words[:splitAt])
    tail = " ".join(words[splitAt:])
    if corruptRate > 0:
        head = corrupt(head, randomGenerator, rate=corruptRate)
        tail = corrupt(tail, randomGenerator, rate=corruptRate)
    out = prompt
    if mode == "forward":
        aboveLineMatch = ABOVE_LINE.search(out)
        if not aboveLineMatch:
            return None
        previousParts = [] if aboveLineMatch.group(1).startswith("(") else [part.strip() for part in aboveLineMatch.group(1).split(" | ")]
        newAbove = (
            (previousParts[-1:] + [f"{head} [text-only]"]) if previousParts else [f"{head} [text-only]"]
        )
        out = ABOVE_LINE.sub(lambda _: "Above: " + " | ".join(newAbove), out, count=1)
        out = replace_row_caption(out, tail)
        return out
    if mode == "trailing":
        aboveLineMatch = BELOW_LINE.search(out)
        if not aboveLineMatch:
            return None
        nextParts = [] if aboveLineMatch.group(1).startswith("(") else [part.strip() for part in aboveLineMatch.group(1).split(" | ")]
        newBelow = ([f"{tail} [text-only]"] + nextParts[:1]) if nextParts else [f"{tail} [text-only]"]
        out = replace_row_caption(out, head)
        out = BELOW_LINE.sub(lambda _: "Below: " + " | ".join(newBelow), out, count=1)
        return out
    if mode == "paired" and previousPair is not None:
        previousHead, previousTail = previousPair
        aboveMatch, belowMatch = ABOVE_LINE.search(out), BELOW_LINE.search(out)
        if not (aboveMatch and belowMatch):
            return None
        nextParts = (
            [] if belowMatch.group(1).startswith("(") else [part.strip() for part in belowMatch.group(1).split(" | ")]
        )
        newAbove = f"{previousHead} [amount] | {previousTail} [text-only]"
        newBelow = " | ".join(
            ([f"{tail} [text-only]"] + nextParts[:1]) if nextParts else [f"{tail} [text-only]"]
        )
        out = ABOVE_LINE.sub(lambda _: "Above: " + newAbove, out, count=1)
        out = replace_row_caption(out, head)
        out = BELOW_LINE.sub(lambda _: "Below: " + newBelow, out, count=1)
        return out
    return None


def flip_direction(text):
    return re.sub(
        r"\b(from|to)\b|inflow|outflow",
        lambda wordMatch: FLIP[wordMatch[0].lower()],
        text,
        count=1,
        flags=re.I,
    )


def augment_fold(
    trainRows,
    vocab,
    seed,
    glossPerPhrase=8,
    corruptCopies=1,
    splitCopies=0,
    includeHardNegatives=False,
):
    randomGenerator = random.Random(seed)
    byClass = defaultdict(list)
    out = []

    for trainRow in trainRows:
        repaired = dict(trainRow, prompt=repair_prompt(trainRow["prompt"], vocab), augmented=False)
        out.append(repaired)
        byClass[trainRow["label"]].append(repaired)

    for trainRow in trainRows:
        caption = extract_row_caption(trainRow["prompt"])
        if not caption:
            continue
        copies = corruptCopies if trainRow["label"] != NONE else (1 if randomGenerator.random() < 0.20 else 0)
        for _ in range(copies):
            text = caption
            if trainRow["label"] != NONE and randomGenerator.random() < 0.50:
                text = decorate(text, randomGenerator)
            text = corrupt(text, randomGenerator, rate=0.65)
            if text != caption:
                out.append(dict(trainRow, prompt=replace_row_caption(trainRow["prompt"], text), augmented=True))

    expandedSet = set(EXPANDED)
    for cls, pipeGlosses in GLOSSES_BY_CLASS.items():
        target = cls if cls in expandedSet else NONE
        hosts = byClass.get(target, [])
        if not hosts:
            continue
        phrases = [phrase.strip() for phrase in pipeGlosses.split("|") if phrase.strip()]
        drawCount = glossPerPhrase if target != NONE else max(2, glossPerPhrase // 3)
        for phrase in phrases:
            for _ in range(drawCount):
                host = randomGenerator.choice(hosts)
                styled = decorate(phrase, randomGenerator)
                if randomGenerator.random() < 0.35:
                    styled = randomGenerator.choice(CONTEXT_TEMPLATES).format(phrase)
                styled = corrupt(styled, randomGenerator, rate=0.25)
                out.append(
                    dict(
                        host,
                        prompt=replace_row_caption(host["prompt"], styled),
                        augmented=True,
                        sec_valid=target != NONE,
                    )
                )

    for firstClass, secondClass in DIRECTIONAL_EXPANDED:
        for sourceClass, destinationClass in ((firstClass, secondClass), (secondClass, firstClass)):
            hosts = byClass.get(sourceClass, [])
            if not hosts:
                continue
            for host in hosts:
                if destinationClass not in host["allowed"]:
                    continue
                caption = extract_row_caption(host["prompt"])
                flipped = flip_direction(caption)
                if flipped != caption:
                    out.append(
                        dict(
                            host,
                            label=destinationClass,
                            prompt=replace_row_caption(host["prompt"], flipped),
                            augmented=True,
                        )
                    )
                    template = randomGenerator.choice(CONTEXT_TEMPLATES).format(flipped)
                    out.append(
                        dict(
                            host,
                            label=destinationClass,
                            prompt=replace_row_caption(host["prompt"], corrupt(template, randomGenerator, rate=0.25)),
                            augmented=True,
                        )
                    )

    if splitCopies > 0:
        for trainRow in trainRows:
            caption = extract_row_caption(trainRow["prompt"])
            words = caption.split()
            if len(words) < 2:
                continue
            splitCount = splitCopies if trainRow["label"] != NONE else (1 if randomGenerator.random() < 0.15 else 0)
            for splitPosition in range(splitCount):
                mode = "forward" if (splitPosition % 2 == 0 and randomGenerator.random() < 0.55) else "trailing"
                splitPrompt = split_row_prompt(trainRow["prompt"], randomGenerator, mode=mode, corruptRate=0.20)
                if splitPrompt:
                    out.append(dict(trainRow, prompt=splitPrompt, augmented=True))
            if trainRow["label"] != NONE and len(words) >= 4 and randomGenerator.random() < 0.15:
                trunc = " ".join(words[:-1])
                out.append(dict(trainRow, prompt=replace_row_caption(trainRow["prompt"], trunc), augmented=True))
        for firstClass, secondClass in DIRECTIONAL_EXPANDED:
            for sourceClass, destinationClass in ((firstClass, secondClass), (secondClass, firstClass)):
                for host in byClass.get(sourceClass, [])[:120]:
                    caption = extract_row_caption(host["prompt"])
                    opposite = flip_direction(caption)
                    if opposite == caption or len(caption.split()) < 3:
                        continue
                    captionWords, oppositeWords = caption.split(), opposite.split()
                    previousHead, previousTail = " ".join(oppositeWords[:-1]), oppositeWords[-1]
                    paired = split_row_prompt(
                        host["prompt"], randomGenerator, mode="paired", corruptRate=0.15, previousPair=(previousHead, previousTail)
                    )
                    if paired:
                        out.append(dict(host, prompt=paired, augmented=True))
                    if destinationClass in host["allowed"]:
                        oppositeRow = dict(host, label=destinationClass, prompt=replace_row_caption(host["prompt"], opposite))
                        pairedPrompt = split_row_prompt(
                            oppositeRow["prompt"],
                            randomGenerator,
                            mode="paired",
                            corruptRate=0.15,
                            previousPair=(" ".join(captionWords[:-1]), captionWords[-1]),
                        )
                        if pairedPrompt:
                            out.append(dict(oppositeRow, prompt=pairedPrompt, augmented=True))

    if includeHardNegatives:
        equityHosts = byClass.get("equity", [])
        if equityHosts:
            for beginningNegative in BEGINNING_NEGATIVES:
                for _ in range(8):
                    host = randomGenerator.choice(equityHosts)
                    styled = corrupt(beginningNegative, randomGenerator, rate=0.20)
                    out.append(
                        dict(
                            host,
                            label=NONE,
                            prompt=replace_row_caption(host["prompt"], styled),
                            augmented=True,
                        )
                    )

    assert len(OPPOSITES) >= 4
    return out
