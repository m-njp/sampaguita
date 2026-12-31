"""Unknown-caption discovery (report only)."""

import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from sampaguita.model.trainingLabels import text_vote

MIN_CLUSTER = 3
TOP = 8
OUT = Path("results/dashboard/development/unknown_captions.json")


def has_amount(row):
    return any(amount.get("cells") for amount in (row.get("amounts") or {}).values())


def unknown_rows(blocks, decisions, book, group):
    out = []
    for block in blocks:
        if block.get("status") != "ok" or block.get("role") not in ("position", "performance"):
            continue
        for row in block["rows"]:
            if not row.get("key") or not has_amount(row):
                continue
            decision = decisions.get(row["id"]) or {}
            if text_vote(row) or (decision.get("cls") and not decision.get("ood")):
                continue
            out.append(
                dict(
                    book=book,
                    group=group,
                    row=row["id"],
                    role=block["role"],
                    section=row.get("section") or "",
                    key=row["key"],
                    text=row.get("scrubbed") or row["caption"],
                    top=decision.get("top"),
                    ood=bool(decision.get("ood")),
                )
            )
    return out


def cluster(rows):
    from sklearn.cluster import HDBSCAN
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_distances

    byKey, texts = defaultdict(list), {}
    for row in rows:
        byKey[row["key"]].append(row)
        texts.setdefault(row["key"], row["text"])
    keys = sorted(key for key in byKey if texts.get(key))
    if len(keys) < MIN_CLUSTER:
        return dict(captions=len(keys), rows=len(rows), clusters=[], noise=dict(captions=len(keys)))
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
    distances = cosine_distances(vectorizer.fit_transform([texts[key] for key in keys])).astype(np.float64)
    labels = HDBSCAN(min_cluster_size=MIN_CLUSTER, metric="precomputed", copy=True).fit_predict(
        distances
    )
    groups = defaultdict(list)
    for key, label in zip(keys, labels, strict=True):
        groups[int(label)].append(key)

    def describe(members):
        hits = [row for member in members for row in byKey[member]]
        ranked = sorted(members, key=lambda member: (-len(byKey[member]), texts[member]))
        return dict(
            captions=len(members),
            rows=len(hits),
            municipalities=len({hit["group"] for hit in hits}),
            roles=dict(Counter(hit["role"] for hit in hits).most_common()),
            sections=dict(Counter(hit["section"] or "(silent)" for hit in hits).most_common()),
            model_top=dict(Counter(hit["top"] or "(none)" for hit in hits).most_common(3)),
            ood_rows=sum(hit["ood"] for hit in hits),
            examples=[dict(caption=texts[member], rows=len(byKey[member])) for member in ranked[:TOP]],
        )

    clusters = [describe(members) | dict(cluster=clusterLabel) for clusterLabel, members in groups.items() if clusterLabel >= 0]
    clusters.sort(key=lambda cluster: (-cluster["rows"], cluster["examples"][0]["caption"]))
    for clusterPosition, cluster in enumerate(clusters):
        cluster["cluster"] = clusterPosition
    noise = describe(groups[-1]) if groups.get(-1) else dict(captions=0, rows=0)
    return dict(
        method="TF-IDF char_wb 3-5 n-grams, cosine distance, HDBSCAN(min_cluster_size=3)",
        captions=len(keys),
        rows=len(rows),
        clustered_captions=sum(cluster["captions"] for cluster in clusters),
        clusters=clusters,
        noise=noise,
    )


def development():
    from sampaguita.structure.workbookPanels import group, pool_books, structure

    decisions = json.loads(Path("artifacts/model/decisions_v25p.json").read_text(encoding="utf8"))
    rows = []
    for workbook, sheets, year in pool_books():
        blocks, _ = structure(workbook, sheets, year)
        rows += unknown_rows(blocks, decisions, workbook["book_sha"], group(workbook))
    report = cluster(rows) | dict(scope="development pool: Cagayan cache and the development workbooks")
    OUT.write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf8")
    return report
