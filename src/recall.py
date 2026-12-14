"""Shared local retrieval, explicit feedback and evidence selection."""

import hashlib
import math
import os
import re
import time
from collections import Counter, OrderedDict
from threading import Lock

from src import embeddings
from src.catalog import CatalogError, LEARNING_CUES
from src.search_prompt import alternatives, interpret, matches_text, query_expression
from src.study_context import clean_ocr_text, terms

# Sparse concept vectors. Bump VERSION when changing the vocabulary.
VERSION = 1
CONCEPTS = {
    "cycle detection": r"floyd|cycle detection|linked list cycle|tortoise|hare|rabbit|different speeds|fast and slow|slow (?:and |aur )?fast|tez aur dheere|kachua|खरगोश",
    "binary search": r"binary search|halv(?:e|es|ing)|sorted array|half each|aadha|आधा|guess the number",
    "dynamic programming": r"dynamic programming|memoiz\w*|subproblems?|previous calculations|purani calculations|बार बार गणना",
    "caching": r"cach(?:e|es|ing)|database repeatedly|avoid hitting|baar baar database|remember responses|lru|redis",
    "spatial indexing": r"geospatial|spatial index|geohash|nearby drivers?|nearest cab|uber|paas wali cab",
    "retrieval": r"rag|retrieval augmented|grounding|hallucinations?|source citations?|galat jawab",
    "embeddings": r"embeddings?|cosine similarity|semantic search|vector search|similar meaning",
    "agents": r"agents?|agentic|tool calling|function calling|tools? choose|khud tool",
    "MCP": r"mcp|model context protocol|tool discovery|discover tools",
    "sliding window": r"sliding window|contiguous subarray|longest substring|moving window",
    "rate limiting": r"rate limit\w*|token bucket|too many requests|throttl\w*|request bursts?",
    "queues": r"queues?|background jobs?|worker pool|asynchronous tasks?|kaam baad",
    "graphs": r"breadth first|depth first|bfs|dfs|graph traversal|shortest path|sabse chota rasta",
}
PATTERNS = {name: re.compile(r"(?<!\w)(?:" + pattern + r")(?!\w)", re.I)
            for name, pattern in CONCEPTS.items()}


def concepts(text):
    return {name for name, pattern in PATTERNS.items() if pattern.search(text)}


def normalized(query):
    if not isinstance(query, str) or not 0 < len(query.strip()) <= 512:
        raise CatalogError("Enter a query of up to 512 characters.")
    return " ".join(query.casefold().split())


def feedback(catalog, query, reel_id, vote):
    key = normalized(query)
    if type(vote) is not int or vote not in (-1, 0, 1) or not isinstance(reel_id, str):
        raise CatalogError("Choose a match, rejection or reset.")
    with catalog.connect(create=True) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT id FROM reels WHERE shortcode=?", (reel_id,)).fetchone()
        if not row:
            raise CatalogError("Unknown reel.")
        if vote:
            db.execute("""INSERT INTO recall_feedback VALUES(?,?,?,unixepoch())
                          ON CONFLICT(query,reel_id) DO UPDATE SET vote=excluded.vote, updated=excluded.updated
                          WHERE vote<>excluded.vote""", (key, row[0], vote))
        else:
            db.execute("DELETE FROM recall_feedback WHERE query=? AND reel_id=?", (key, row[0]))
        db.execute("UPDATE recall_version SET revision=revision+1")
    return {"vote": vote}


def prepare(catalog):
    """Backfill old catalogs and only encode dirty records thereafter."""
    with catalog.connect() as db:
        ready = db.execute("SELECT 1 FROM sqlite_master WHERE name='recall_index_state'").fetchone()
    with catalog.connect(create=not ready) as db, db:
        missing = """SELECT s.rowid, s.terms FROM reel_search s
                     LEFT JOIN recall_concepts c ON c.reel_id=s.rowid
                     WHERE c.version IS NULL OR c.version<>?"""
        if db.execute("SELECT concepts FROM recall_index_state").fetchone()[0] != VERSION:
            db.execute("BEGIN IMMEDIATE")
            db.executemany("INSERT OR REPLACE INTO recall_concepts VALUES(?,?,?)", (
                (rid, "|".join(sorted(concepts(text))), VERSION)
                for rid, text in db.execute(missing, (VERSION,))))
            db.execute("UPDATE recall_index_state SET concepts=?", (VERSION,))
            db.execute("UPDATE recall_version SET revision=revision+1")


def semantic_scores(db, query, eligible, path):
    labels = concepts(query)
    scores = {}
    if labels:
        for rid, stored in db.execute("SELECT reel_id,labels FROM recall_concepts WHERE labels<>'' ORDER BY reel_id"):
            if rid in eligible:
                other = set(stored.split("|"))
                overlap = len(labels & other)
                if overlap:
                    scores[rid] = overlap / math.sqrt(len(labels) * len(other))
    mode = "concepts"
    if path and eligible:
        for rid, score in embeddings.matches(db, path, query, eligible):
            if score >= 0.48:
                scores[rid] = max(scores.get(rid, 0), score)
        mode = "multilingual + concepts"
    return scores, mode


_cache = OrderedDict()
_lock = Lock()


def rank(db, catalog, query, filters, strategy, path):
    words, learning = interpret(query)
    groups = tuple(dict.fromkeys(alternatives(word) for word in words))
    conditions, params = catalog.filters(None, **filters)
    where = " AND ".join(conditions) or "1"
    eligible = dict(db.execute(f"""SELECT r.id, t.caption IS NOT NULL FROM reels r
        LEFT JOIN reel_captions t ON t.reel_id=r.id WHERE {where}
        ORDER BY r.saved_timestamp DESC, r.id DESC""", params))
    related = False
    lexical = []
    if groups and strategy != "semantic":
        sql = f"""SELECT r.id FROM reels r JOIN reel_search ON r.id=reel_search.rowid
                  WHERE {where} AND reel_search MATCH ?
                  ORDER BY bm25(reel_search),r.saved_timestamp DESC,r.id DESC"""
        lexical = [row[0] for row in db.execute(sql, (*params, query_expression(groups, " AND ")))]
        if not lexical and len(groups) > 1:
            focused = tuple(g for g in groups if "artificial intelligence" not in g) or groups
            lexical = [row[0] for row in db.execute(sql, (*params, query_expression(focused, " OR ")))]
            related = bool(lexical)
    semantic, mode = {}, "off"
    if strategy != "lexical":
        semantic, mode = semantic_scores(db, query, eligible, path)
    scores = Counter()
    reasons = {}
    for channel, order in (("keyword", lexical), ("meaning", sorted(semantic, key=semantic.get, reverse=True))):
        for position, rid in enumerate(order, 1):
            scores[rid] += 1 / (60 + position)
            reasons.setdefault(rid, []).append(channel)
    votes = {}
    if strategy == "personal":
        query_terms = terms(query)
        if len(query_terms) >= 2:
            recent = db.execute("""SELECT query,reel_id FROM recall_feedback WHERE vote=1 AND query<>?
                                   ORDER BY updated DESC,reel_id LIMIT 200""", (query,))
            boosted = set()
            for previous, rid in recent:
                if rid not in scores or rid in boosted:
                    continue
                prior_terms = terms(previous)
                similarity = len(prior_terms & query_terms) / len(prior_terms | query_terms)
                if similarity >= 0.6:
                    scores[rid] += 0.006 * similarity
                    reasons[rid].append("similar confirmed search")
                    boosted.add(rid)
        for rid, vote in db.execute("SELECT reel_id,vote FROM recall_feedback WHERE query=?", (query,)):
            if rid in eligible:
                votes[rid] = vote
                if vote > 0 or rid in scores:
                    scores[rid] += 0.04 * vote
                    reasons.setdefault(rid, []).append("confirmed" if vote > 0 else "rejected")
    if learning:
        for rid, caption in db.execute("SELECT reel_id,caption FROM reel_captions"):
            if rid in scores and any(cue in caption.casefold() for cue in LEARNING_CUES):
                scores[rid] += 0.018
    ordered = sorted(scores, key=scores.get, reverse=True)
    info = {"topic": " ".join(words) or query, "learning": learning,
            "related": related or bool(ordered and not lexical), "semantic": mode}
    return ordered, reasons, votes, sum(eligible[rid] for rid in ordered), info


def search(catalog, query, *, collection=None, collection_id=None, saved_after=None, saved_before=None,
           offset=0, limit=12, strategy="personal", cache=True):
    start = time.perf_counter()
    key = normalized(query)
    filters = dict(collection=collection, collection_id=collection_id, saved_after=saved_after, saved_before=saved_before)
    path = None
    unavailable = False
    if not catalog.path.exists():
        with catalog.connect(create=True):
            pass
    prepare(catalog)
    if strategy != "lexical" and os.getenv("REELMIND_ENCODER"):
        try:
            path = embeddings.model_key(os.environ["REELMIND_ENCODER"])
            embeddings.update(catalog, path)
            embeddings.query_vector(path, key)
        except Exception:
            unavailable = True
            path = None
    with catalog.connect() as db:
        db.execute("BEGIN")
        revision = db.execute("SELECT revision FROM recall_version").fetchone()[0]
        cache_key = (catalog.path, catalog.path.stat().st_ino, revision, key, tuple(filters.values()), strategy, path)
        with _lock:
            result = _cache.get(cache_key) if cache else None
            if result:
                _cache.move_to_end(cache_key)
        hit = result is not None
        if not hit:
            result = rank(db, catalog, key, filters, strategy, path)
            if cache and len(result[0]) <= 5000:
                with _lock:
                    _cache[cache_key] = result
                    if len(_cache) > 64:
                        _cache.popitem(last=False)
        ordered, reasons, votes, captioned, info = result
        ids = ordered[offset:offset + limit]
        marks = ",".join("?" for _ in ids)
        rows = {r["id"]: r for r in db.execute(f"""SELECT r.*,t.caption FROM reels r
                LEFT JOIN reel_captions t ON t.reel_id=r.id WHERE r.id IN ({marks})""", ids)}
        items = catalog.records(db, [rows[rid] for rid in ids])
    if unavailable:
        info = {**info, "semantic": "concepts (encoder unavailable)"}
    words, learning = interpret(query)
    groups = [alternatives(word) for word in words]
    for item, rid in zip(items, ids):
        caption = rows[rid]["caption"]
        why = " + ".join(reasons[rid])
        if caption and matches_text(groups, caption):
            why = "Caption match · " + why
        if learning and caption:
            cue = next((cue for cue in LEARNING_CUES if cue in caption.casefold()), None)
            if cue:
                why += " · " + cue
        item.update(caption=caption, match_reason=why, vote=votes.get(rid, 0))
    return {"items": items, "total": len(ordered), "captioned": captioned,
            "next_offset": offset + limit if offset + limit < len(ordered) else None,
            "search": {**info, "topic": " ".join(words) or query, "cache_hit": hit,
                       "elapsed_ms": round((time.perf_counter() - start) * 1000, 2)}}


def passages(row, report=None):
    knowledge = row["knowledge"]
    report = report or {}
    segments = report.get("segments") or knowledge["segments"]
    fragments = [("Speech", s["start_s"], s["text"]) for s in segments]
    if not fragments:
        fragments.append(("Speech", None, knowledge["transcript_text"]))
    fragments.append(("Screen", None, clean_ocr_text(report.get("ocr") or knowledge["ocr_text"])))
    fragments.append(("Caption", None, row.get("caption") or ""))
    seen = set()
    for kind, seconds, value in fragments:
        for index in range(0, len(value), 400):
            text = value[index:index + 460].strip()
            if not text or text in seen:
                continue
            seen.add(text)
            rid = row["reel_id"]
            digest = hashlib.sha256(f"{rid}|{kind}|{seconds}|{text}".encode()).hexdigest()[:16]
            yield {"id": digest, "kind": kind, "at_s": seconds, "text": text, "reel_id": rid}


def supporting(query, passages, limit=3):
    words, _ = interpret(query)
    groups = [alternatives(word) for word in words]
    labels = concepts(query)

    def score(item):
        value = item["text"]
        return len(labels & concepts(value)) * 2 + sum(matches_text([g], value) for g in groups)

    ranked = sorted(((score(p), p) for p in passages), key=lambda pair: -pair[0])
    return [item for weight, item in ranked if weight][:limit]


def recall(catalog, query, *, evidence=None, **filters):
    if filters.get("limit", 12) > 20:
        raise CatalogError("Retrieve up to twenty results per evidence page.")
    page = search(catalog, query, **filters)
    by_id = {item["reel_id"]: item for item in page["items"]}
    if not by_id:
        return {**page, "related": {}, "status": "insufficient"}
    for row in catalog.get_knowledge(list(by_id)):
        rid = row["reel_id"]
        report = evidence.report(rid) if evidence else None
        sources = list(passages(row, report))
        item = by_id[rid]
        item["evidence"] = supporting(query, sources)
        item["preview"] = next((p for p in sources if p["kind"] == "Speech" and p not in item["evidence"]), None)
        if not item["preview"] and not item["evidence"] and sources:
            item["preview"] = sources[0]
        item["concepts"] = sorted(concepts(" ".join(p["text"] for p in sources)))
        item["needs_analysis"] = (report or {}).get("state") != "ready" and not any(
            p["kind"] != "Caption" for p in sources)
        item["caption"] = (item["caption"] or "")[:240]
    labels = {name for item in by_id.values() for name in item["concepts"]}
    neighbors = {name: Counter() for name in labels}
    if labels:
        with catalog.connect() as db:
            for stored, in db.execute("SELECT labels FROM recall_concepts WHERE labels LIKE '%|%'"):
                group = set(stored.split("|"))
                for name in labels & group:
                    neighbors[name].update(group - {name})
    page["related"] = {name: dict(neighbors[name].most_common(4)) for name in sorted(labels)}
    page["status"] = "excerpts" if any(item["evidence"] for item in by_id.values()) else "insufficient"
    return page
