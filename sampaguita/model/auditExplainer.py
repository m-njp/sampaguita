"""Narrative audit explainer: links a workbook discrepancy to the auditor's own words (advisory)."""

import argparse
import hashlib
import json
import os
import re
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from sampaguita.core.shared import CENT
from sampaguita.model.claimGrounding import (
    ACCOUNTS,
    CONFIDENCE,
    FUNDS,
    allowed_accounts,
    ground_all,
    values,
)
from sampaguita.model.claimGrounding import TERMS as ACCOUNT_PATTERNS
from sampaguita.pdfReview.narrativeSearch import amounts as narrativeAmounts
from sampaguita.pdfReview.narrativeSearch import clean as cleanText

ROOT = Path("artifacts/model/explainer")
INPUTS = ROOT / "inputs.jsonl"
CACHE = ROOT / "cache"
REPORT = Path("results/dashboard/development/explanations.json")
PAGES = Path("cache/pages.jsonl")
SEED = 20261216
TOP_ANOMALIES = 20
PAGES_SHOWN = 2
WINDOW = 3000
MAX_PROMPT_TOKENS = 8000
MAX_NEW_TOKENS = 1536
TERMS = {
    "reciprocal": (
        "due from other fund",
        "due to other fund",
        "inter-fund",
        "interfund",
        "reciprocal",
        "other funds",
        "not reconciled",
        "unreconciled",
        "eliminat",
    ),
    "drrmf": ("drrm", "disaster risk", "trust fund", "unexpended", "unutilized", "transfer", "5%"),
    "anomaly": (
        "not reconciled",
        "discrepanc",
        "misstat",
        "overstat",
        "understat",
        "unrecorded",
        "not recorded",
        "difference",
        "variance",
    ),
}
ACCOUNT_TERMS = {
    "sender": ("drrm", "transfer"),
    "closing": ("drrm", "trust"),
    "due_from": ("due from",),
    "due_to": ("due to",),
    "cash": ("cash",),
    "receivable": ("receivable",),
    "inventories": ("inventor",),
    "ppe": ("property, plant", "ppe"),
    "payable": ("payable",),
    "original_mooe": ("mooe", "maintenance and other", "operating expense", "expense", "expenditure"),
    "prior_mooe": ("mooe", "maintenance and other", "operating expense", "expense", "expenditure"),
    "original_expenses": ("operating expense", "expense", "expenditure", "disbursement"),
    "prior_expenses": ("operating expense", "expense", "expenditure", "disbursement"),
}


def cents(amount):
    return Decimal(str(amount)).quantize(CENT)


def peso(amount):
    return "not found" if amount in (None, "") else f"{cents(amount):,}"


def discrepancies():
    out = []
    with open("results/sourceLedgers/reciprocal.jsonl", encoding="utf8") as reciprocalStream:
        for record in map(json.loads, reciprocalStream):
            if record["fund"] == "CONSOLIDATED" and record["status"] in ("IMBALANCE", "PARTIAL_IMBALANCE"):
                out.append(
                    dict(
                        id=f"reciprocal|{record['town']}|{record['year']}",
                        kind="reciprocal",
                        town=record["town"],
                        year=int(record["year"]),
                        fund="CONSOLIDATED",
                        amounts=[record["residual"], record["due_from"], record["due_to"]],
                        text=(
                            f"Consolidated Due from Other Funds {peso(record['due_from'])} and Due to Other "
                            f"Funds {peso(record['due_to'])} do not eliminate; residual {peso(record['residual'])} "
                            f"({record['status']})."
                        ),
                    )
                )
    with open("results/sourceLedgers/drrmf_workbook.jsonl", encoding="utf8") as reciprocalStream:
        for record in map(json.loads, reciprocalStream):
            if record["status"] in ("CLOSING_BELOW_SENDER", "CONFLICT"):
                out.append(
                    dict(
                        id=f"drrmf|{record['town']}|{record['year']}",
                        kind="drrmf",
                        town=record["town"],
                        year=int(record["year"]),
                        fund="TF",
                        amounts=[amount for amount in (record.get("residual"), record.get("sender"), record.get("closing")) if amount],
                        text=(
                            f"LDRRMF transfer from the General Fund {peso(record.get('sender'))} against the "
                            f"Trust Fund DRRMF closing balance {peso(record.get('closing'))} ({record['status']})."
                        ),
                    )
                )
    towns = {}
    with open("results/sourceLedgers/reciprocal.jsonl", encoding="utf8") as reciprocalStream:
        for record in map(json.loads, reciprocalStream):
            for evidence in record.get("evidence", []):
                towns[evidence["sha256"]] = record["town"]
    ranked = [json.loads(line) for line in open("results/anomalyRanking/ranked.jsonl", encoding="utf8")]
    register = _register()
    for record in ranked[:TOP_ANOMALIES]:
        town = register.get(record["id"].split("-")[0])
        if not town:
            continue
        top = record["top"][0]
        out.append(
            dict(
                id=f"anomaly|{record['id']}",
                kind="anomaly",
                town=town,
                year=int(record["id"].split("-")[1]),
                fund="UNKNOWN",
                accounts=top.get("operands", []),
                amounts=[],
                text=(
                    f"Unusual ratio: {top['formula']} is {top['actual']:.4f}, expected "
                    f"{top['expected']:.4f}; operands {', '.join(top.get('operands', []))}."
                ),
            )
        )
    return out


def _register():
    data = json.loads(Path("results/anomalyRanking/register.json").read_text(encoding="utf8"))
    return {str(record["id"]).split("-")[0]: record["town"] for record in data if record.get("id") and record.get("town")}


def pages_by_document():
    docs = defaultdict(dict)
    with open(PAGES, encoding="utf8") as pageStream:
        for page in map(json.loads, pageStream):
            docs[page["town"], int(page["year"])][page["page"]] = page["text"]
    return docs


def retrieve(discrepancy, docs):
    pages = docs.get((discrepancy["town"], discrepancy["year"]), {})
    terms = TERMS[discrepancy["kind"]] + tuple(term for account in discrepancy.get("accounts", []) for term in ACCOUNT_TERMS.get(account, ()))
    accts = sorted(allowed_accounts(discrepancy["kind"], discrepancy.get("accounts", ())))
    accountPats = [re.compile(pattern, flags=re.I) for account in accts for pattern in ACCOUNT_PATTERNS.get(account, ())]
    want = {cents(amount).copy_abs() for amount in discrepancy["amounts"] if amount and cents(amount)}
    ranked = []
    for pageNumber, text in pages.items():
        flat = cleanText(text)
        low = flat.lower()
        hits = sum(low.count(term) for term in terms)
        regexHits = sum(1 for accountPattern in accountPats if accountPattern.search(flat))
        money = sum(1 for value in values(flat) if value.quantize(CENT) in want)
        if hits or regexHits or money:
            ranked.append((5 * money + hits + 2 * regexHits, -pageNumber, pageNumber))
    ranked.sort(reverse=True)
    return {pageNumber: pages[pageNumber] for _, _, pageNumber in ranked[:PAGES_SHOWN]}


def window(text, terms):
    flat = " ".join(text.split())
    low = flat.lower()
    hits = [offset for term in terms if (offset := low.find(term)) >= 0]
    start = max(0, min(hits) - WINDOW // 3) if hits else 0
    return flat[start : start + WINDOW]


def prompt(discrepancy, shown):
    parts = [
        "A workbook check found this discrepancy in a Philippine municipality's financial statements:",
        f"  {discrepancy['town']}, fiscal year {discrepancy['year']}: {discrepancy['text']}",
        "",
        "Below are pages of the Commission on Audit Executive Summary for the same year.",
    ]
    for pageNumber, text in shown.items():
        parts += [f"--- PAGE {pageNumber} ---", text, ""]
    parts += [
        "Find audit observations on these pages that could explain the discrepancy. Answer with one",
        'JSON object only: {"links": [{"cause": str, "fund": one of ' + json.dumps(list(FUNDS)) + ",",
        '"account": one of ' + json.dumps(list(ACCOUNTS)) + ', "page": int, "quote": str,',
        '"amount": str or null, "confidence": one of ' + json.dumps(list(CONFIDENCE)) + "}]}.",
        "Copy the quote word for word from one page (20 to 600 characters). Copy an amount only if it",
        'is printed inside your quote; never compute or round an amount. If nothing on the pages relates, answer {"links": []}.',
    ]
    return "\n".join(parts)


def prepare():
    docs = pages_by_document()
    ROOT.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(INPUTS, "w", encoding="utf8", newline="\n") as inputStream:
        for discrepancy in discrepancies():
            pages = retrieve(discrepancy, docs)
            terms = TERMS[discrepancy["kind"]]
            shown = {pageNumber: window(pageText, terms) for pageNumber, pageText in pages.items()}
            promptText = prompt(discrepancy, shown)
            inputStream.write(
                json.dumps(
                    dict(discrepancy, shown=shown, prompt=promptText, sha=hashlib.sha256(promptText.encode()).hexdigest()),
                    ensure_ascii=False,
                    sort_keys=True,
                )
                + "\n"
            )
            count += 1
    print("discrepancies", count)


def generate():
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["USE_HUB_KERNELS"] = "NO"
    import time

    import torch
    from transformers import AutoModelForCausalLM

    from sampaguita.model.qwenClassifier import WEIGHTS, tokenizer, verify_weights

    verify_weights()
    textTokenizer = tokenizer()
    textTokenizer.padding_side = "left"
    model = (
        AutoModelForCausalLM.from_pretrained(
            WEIGHTS, dtype=torch.bfloat16, local_files_only=True, use_kernels=False
        )
        .cuda()
        .eval()
    )
    CACHE.mkdir(parents=True, exist_ok=True)
    torch.cuda.reset_peak_memory_stats()
    items = [json.loads(line) for line in open(INPUTS, encoding="utf8")]
    for position, discrepancy in enumerate(items):
        out = CACHE / f"{discrepancy['sha']}.json"
        if out.exists() or not discrepancy["shown"]:
            continue
        text = textTokenizer.apply_chat_template(
            [{"role": "user", "content": discrepancy["prompt"]}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=True,
        )
        ids = textTokenizer(text, return_tensors="pt").to("cuda")
        if ids["input_ids"].shape[1] > MAX_PROMPT_TOKENS:
            raise ValueError(f"Prompt over {MAX_PROMPT_TOKENS} tokens: {discrepancy['id']}")
        torch.manual_seed(SEED + position)
        startTime = time.perf_counter()
        with torch.no_grad():
            generated = model.generate(
                **ids,
                max_new_tokens=MAX_NEW_TOKENS,
                do_sample=True,
                temperature=0.6,
                top_p=0.95,
                top_k=20,
                min_p=0.0,
                pad_token_id=textTokenizer.pad_token_id,
            )
        new = generated[0, ids["input_ids"].shape[1] :]
        out.write_text(
            json.dumps(
                dict(
                    id=discrepancy["id"],
                    output=textTokenizer.decode(new, skip_special_tokens=True),
                    prompt_tokens=int(ids["input_ids"].shape[1]),
                    new_tokens=int(len(new)),
                    seconds=round(time.perf_counter() - startTime, 1),
                    peak_vram_gb=round(torch.cuda.max_memory_allocated() / 1e9, 3),
                ),
                ensure_ascii=False,
            ),
            encoding="utf8",
        )
        print(position, discrepancy["id"], len(new), "tokens", flush=True)


def ground():
    items = [json.loads(line) for line in open(INPUTS, encoding="utf8")]
    records, dropped, stats = [], Counter(), Counter()
    seconds, peak = [], 0.0
    for discrepancy in items:
        if not discrepancy["shown"]:
            stats["no page retrieved"] += 1
            continue
        path = CACHE / f"{discrepancy['sha']}.json"
        if not path.exists():
            stats["not generated"] += 1
            continue
        generated = json.loads(path.read_text(encoding="utf8"))
        seconds.append(generated["seconds"])
        peak = max(peak, generated["peak_vram_gb"])
        workbook = {cents(amount).copy_abs() for amount in discrepancy["amounts"] if amount}
        shown = {int(pageNumber): pageText for pageNumber, pageText in discrepancy["shown"].items()}
        accounts = allowed_accounts(discrepancy["kind"], discrepancy.get("accounts", ()))
        published, why, valid = ground_all(generated["output"], shown, workbook, accounts)
        stats["schema valid" if valid else "schema invalid"] += 1
        stats["claims published"] += len(published)
        stats["claims dropped"] += len(why)
        dropped.update(why)
        records.append(
            dict(
                id=discrepancy["id"],
                kind=discrepancy["kind"],
                town=discrepancy["town"],
                year=discrepancy["year"],
                discrepancy=discrepancy["text"],
                pages=sorted(shown),
                links=published,
                dropped=why,
            )
        )
    report = dict(
        label="advisory: model-suggested links, each quote verified verbatim on the cited page",
        discrepancies=len(items),
        stats=dict(stats),
        dropped_reasons=dict(dropped),
        grounded_rate_of_published=1.0 if stats["claims published"] else None,
        seconds_per_discrepancy=round(sum(seconds) / len(seconds), 1) if seconds else None,
        peak_vram_gb=peak,
        recall=recall(records),
        records=records,
    )
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf8")
    print(json.dumps({field: report[field] for field in ("stats", "dropped_reasons", "recall")}, indent=1))


def recall(records):
    import csv

    reviewed = defaultdict(set)
    with open("results/transferReview/passages.csv", encoding="utf-8-sig", newline="") as passageStream:
        for row in csv.DictReader(passageStream):
            reviewed[row["town"], int(row["year"])].add(int(row["page"]))
    cases = [(record, reviewed[record["town"], record["year"]]) for record in records if (record["town"], record["year"]) in reviewed]
    hit = sum(1 for record, pages in cases if {link["page"] for link in record["links"]} & pages)
    shown = sum(1 for record, pages in cases if set(record["pages"]) & pages)
    return dict(cases=len(cases), reviewed_page_shown=shown, reviewed_page_cited=hit)


def _split_candidates(pageText):
    flat = cleanText(pageText)
    if not flat:
        return []
    parts = [segment.strip() for segment in re.split(r"(?<=[.;])\s+(?=[A-Z0-9₱P])", flat) if segment.strip()]
    out = []
    for position, segment in enumerate(parts):
        for cand in (segment, f"{segment} {parts[position + 1]}" if position + 1 < len(parts) and len(segment) < 180 else ""):
            cand = cand.strip()
            if 20 <= len(cand) <= 580 and cand in flat:
                out.append(cand)
            elif len(cand) > 580:
                snippet = cand[:575].rsplit(" ", 1)[0].strip()
                if 20 <= len(snippet) <= 580 and snippet in flat:
                    out.append(snippet)
    return list(dict.fromkeys(out))


CAUSE_CUES = (
    "not reconciled",
    "unreconciled",
    "discrepanc",
    "unexpended",
    "unutilized",
    "transfer",
    "eliminat",
    "difference",
    "variance",
    "misstat",
    "overstat",
    "understat",
    "unrecorded",
    "not recorded",
    "doubtful",
    "unreliable",
)


def _assemble_links(discrepancy):
    accounts = sorted(allowed_accounts(discrepancy["kind"], discrepancy.get("accounts", ())))
    if not accounts or not discrepancy["shown"]:
        return []
    workbook = {cents(amount).copy_abs() for amount in discrepancy["amounts"] if amount}
    fund = discrepancy["fund"] if discrepancy["fund"] in FUNDS else "UNKNOWN"
    scored = []
    for pageText, text in discrepancy["shown"].items():
        page = int(pageText)
        for cand in _split_candidates(text):
            low = cand.lower()
            matchedAccts = [
                account for account in accounts if any(re.search(accountPattern, cand, flags=re.I) for accountPattern in ACCOUNT_PATTERNS[account])
            ]
            if not matchedAccts:
                continue
            cueHits = sum(1 for causeCue in CAUSE_CUES if causeCue in low)
            moneyHits = [
                (amountMatch.group(0).strip(), amountValue.copy_abs().quantize(CENT)) for amountMatch, amountValue in narrativeAmounts(cand)
            ]
            exact = next((raw for raw, amountValue in moneyHits if amountValue in workbook), None)
            if not exact and cueHits == 0 and not moneyHits:
                continue
            amountRaw = exact or (moneyHits[0][0] if moneyHits else None)
            conf = "high" if exact else ("medium" if cueHits >= 1 else "low")
            score = (10 if exact else 0) + 3 * cueHits + (1 if amountRaw else 0)
            acct = matchedAccts[0]
            cause = (
                f"COA Executive Summary page {page} cites {acct.replace('_', ' ')} with matching amount {amountRaw}."
                if exact
                else f"COA Executive Summary page {page} discusses {acct.replace('_', ' ')} relevant to the {discrepancy['kind']} check."
            )
            scored.append(
                (
                    score,
                    -page,
                    dict(
                        cause=cause,
                        fund=fund,
                        account=acct,
                        page=page,
                        quote=cand,
                        amount=amountRaw,
                        confidence=conf,
                    ),
                )
            )
    scored.sort(key=lambda candidate: (candidate[0], candidate[1]), reverse=True)
    chosen, seenQuotes = [], set()
    for _, _, link in scored:
        if any(link["quote"] in seenQuote or seenQuote in link["quote"] for seenQuote in seenQuotes):
            continue
        seenQuotes.add(link["quote"])
        chosen.append(link)
        if len(chosen) >= 2:
            break
    return chosen


def assemble(reportPath=REPORT):
    items = [json.loads(line) for line in open(INPUTS, encoding="utf8")]
    records, dropped, stats = [], Counter(), Counter()
    startTime = time.perf_counter()
    for discrepancy in items:
        if not discrepancy["shown"]:
            stats["no page retrieved"] += 1
            continue
        workbook = {cents(amount).copy_abs() for amount in discrepancy["amounts"] if amount}
        shown = {int(pageNumber): pageText for pageNumber, pageText in discrepancy["shown"].items()}
        accounts = allowed_accounts(discrepancy["kind"], discrepancy.get("accounts", ()))
        rawLinks = _assemble_links(discrepancy)
        payload = json.dumps(dict(links=rawLinks), ensure_ascii=False)
        published, why, valid = ground_all(payload, shown, workbook, accounts)
        stats["schema valid" if valid else "schema invalid"] += 1
        stats["claims published"] += len(published)
        stats["claims dropped"] += len(why)
        dropped.update(why)
        records.append(
            dict(
                id=discrepancy["id"],
                kind=discrepancy["kind"],
                town=discrepancy["town"],
                year=discrepancy["year"],
                discrepancy=discrepancy["text"],
                pages=sorted(shown),
                links=published,
                dropped=why,
            )
        )
    elapsed = time.perf_counter() - startTime
    report = dict(
        mode="deterministic_citation_assembler",
        label="advisory: deterministically retrieved COA passages, every quote and amount verified by grounding.py",
        discrepancies=len(items),
        stats=dict(stats),
        dropped_reasons=dict(dropped),
        grounded_rate_of_published=1.0 if stats["claims published"] else None,
        seconds_per_discrepancy=round(elapsed / max(1, len(records)), 4),
        total_seconds=round(elapsed, 3),
        peak_vram_gb=0.0,
        recall=recall(records),
        records=records,
    )
    Path(reportPath).parent.mkdir(parents=True, exist_ok=True)
    Path(reportPath).write_text(
        json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf8"
    )
    print(
        json.dumps(
            {field: report[field] for field in ("mode", "stats", "dropped_reasons", "recall", "total_seconds")},
            indent=1,
        )
    )
    return report


def main(arguments=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--generate", action="store_true")
    mode.add_argument("--ground", action="store_true")
    mode.add_argument("--assemble", action="store_true")
    parser.add_argument("--out", type=Path, default=REPORT)
    args = parser.parse_args(arguments)
    if args.prepare:
        prepare()
    elif args.generate:
        generate()
    elif args.assemble:
        assemble(args.out)
    else:
        ground()
