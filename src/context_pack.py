"""Select compact, attributable evidence without making model calls."""

import json

from src.catalog import CatalogError
from src.recall import passages, search, supporting
from src.study_context import terms


def size_bytes(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def evidence_pack(catalog, query, reel_ids=None, collection_id=None, cursor=0,
                  max_bytes=6000, limit=10):
    if reel_ids is not None:
        if collection_id is not None or cursor:
            raise CatalogError("Choose specific reels or a search page.")
        ids = list(dict.fromkeys(reel_ids))
        total, next_cursor = len(ids), None
    else:
        page = search(catalog, query, collection_id=collection_id, offset=cursor, limit=240)
        ids = [item["reel_id"] for item in page["items"]]
        total, next_cursor = page["total"], page["next_offset"]

    result = {"total": total, "next_cursor": next_cursor, "reviewed": 0, "with_media_text": 0,
              "matching_reels": 0, "items": []}
    words = terms(query)
    seen, candidates = set(), []
    for start in range(0, len(ids), 20):
        group = ids[start:start + 20]
        rows = {row["reel_id"]: row for row in catalog.get_knowledge(group)}
        if len(rows) != len(group):
            raise CatalogError("Choose reels from your library.")
        for index, rid in enumerate(group, start):
            row = rows[rid]
            result["reviewed"] += 1
            knowledge = row["knowledge"]
            if knowledge["segments"] or knowledge["ocr_text"] or knowledge["transcript_text"]:
                result["with_media_text"] += 1
            hits = supporting(query, passages(row), limit=3)
            result["matching_reels"] += bool(hits)
            for hit in hits:
                key = " ".join(hit["text"].casefold().split())
                if key in seen:
                    continue
                seen.add(key)
                tokens = terms(key)
                relevance = (0.55 * len(words & tokens) / max(len(words), 1)
                             + 0.3 / (1 + index / 10) + 0.15 * (hit["kind"] != "Caption"))
                candidates.append([relevance, 0, tokens, dict(hit, url=row["url"])])

    # Greedy maximal marginal relevance. Update only against the newest selection.
    while candidates and len(result["items"]) < limit:
        best = max(range(len(candidates)), key=lambda i: .65*candidates[i][0] - .35*candidates[i][1])
        _, penalty, tokens, item = candidates.pop(best)
        if penalty >= .9:
            continue
        result["items"].append(item)
        if size_bytes(result) > max_bytes:
            result["items"].pop()
            continue
        for candidate in candidates:
            other = candidate[2]
            overlap = len(tokens & other) / max(1, len(tokens | other))
            if item["reel_id"] == candidate[3]["reel_id"]:
                overlap = max(.6, overlap)
            candidate[1] = max(candidate[1], overlap)
    return result


def save_insight(catalog, title, body, reel_ids):
    ids = list(dict.fromkeys(reel_ids))
    rows = catalog.get_knowledge(ids)
    if len(rows) != len(ids):
        raise CatalogError("Choose reels from your library.")
    return catalog.keep_idea(body, title=title, sources=sorted(r["url"] for r in rows), deduplicate=True)
