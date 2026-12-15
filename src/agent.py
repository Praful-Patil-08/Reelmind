"""Tool-calling Gemini agent for ReelMind Ask Me synthesis and roadmaps."""

import json
import os
import re
import ssl
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from src.recall import search
from src.grounding import Ledger, INSTRUCTIONS
from src.study_context import clean_ocr_text, fix_mojibake, idea_matches


DEFAULT_MODEL = "gemini-3.5-flash-lite"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

TOOL_DECLARATIONS = [
    {
        "name": "search_reels",
        "description": "Search saved Instagram reels by keywords in captions, transcripts, OCR text, and collections.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Topic or keywords to search for."},
                "collection_id": {"type": "INTEGER", "description": "Optional collection ID to restrict search."},
                "limit": {"type": "INTEGER", "description": "Maximum reels to return (1-20)."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_reel_knowledge",
        "description": (
            "Fetch full captions, timestamped speech transcripts, on-screen OCR text, and "
            "analysis status ('ready' vs 'needed') for up to 15 reel IDs."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "reel_ids": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "List of reel shortcodes.",
                },
            },
            "required": ["reel_ids"],
        },
    },
    {
        "name": "list_collections",
        "description": "List saved and personal collections with their IDs, names, and post counts.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "origin": {
                    "type": "STRING",
                    "description": "Optional filter: 'personal' or 'imported'.",
                },
            },
        },
    },
    {
        "name": "list_ideas",
        "description": "Read the user's saved personal notes and discoveries in Ideas, optionally filtered by keywords.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Optional keywords to filter notes."},
            },
        },
    },
    {
        "name": "filter_observatory_reels",
        "description": (
            "Filter the user's currently retrieved Observatory reels when they ask to keep only matching reels "
            "or remove irrelevant ones. Pass the exact reel_ids that should remain."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "kept_reel_ids": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Exact reel_ids to keep in Observatory.",
                },
            },
            "required": ["kept_reel_ids"],
        },
    },
]

BLUEPRINT_PATH = Path(__file__).with_name("ask_blueprint.json")


def load_blueprint(path=None):
    """Load the Ask Me response & guardrail blueprint from JSON."""
    target = Path(path) if path is not None else BLUEPRINT_PATH
    with target.open(encoding="utf-8") as source:
        return json.load(source)


def build_system_instruction(blueprint):
    """Render the Gemini system instruction directly from ask_blueprint.json."""
    lines = [f"You are {blueprint['role']}", "", "DO NOT SHOW (STRICT):"]
    for rule in blueprint.get("do_not_show", []):
        lines.append(f"- {rule}")
    lines.extend(["", "HOW TO RESPOND:"])
    for key, value in blueprint.get("how_to_respond", {}).items():
        lines.append(f"- {key.replace('_', ' ').title()}: {value}")
    examples = blueprint.get("examples", [])
    if examples:
        lines.extend(["", "RESPONSE STYLE EXAMPLES:"])
        for ex in examples:
            lines.append(f"User: {ex['user']}")
            lines.append(f"Assistant: {ex['assistant']}")
    return "\n".join(lines)


def _jargon_rules(blueprint):
    rules = []
    for item in blueprint.get("jargon_replacements", []):
        flags = re.IGNORECASE if item.get("ignore_case") else 0
        rules.append((re.compile(item["pattern"], flags), item["replace"]))
    return tuple(rules)


_INSTAGRAM_URL_RE = re.compile(r"https?://(?:www\.)?instagram\.com/[^\s)\]>\"']+", re.IGNORECASE)
_SHORTCODE_LABEL_RE = re.compile(r"\b(?:shortcode|reel_id|reel\s*id)\s*[:=#]?\s*[`\"']?[A-Za-z0-9_-]{5,}[`\"']?", re.IGNORECASE)
_SECRET_RE = re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{20,}|Bearer\s+\S+)\b")
_LOCAL_PATH_RE = re.compile(r"(?:/Users/[^\s)\]]+|data/private/[^\s)\]]+)")


def _sanitize_answer(text, known_ids=(), blueprint=None):
    """Enforce deterministic output guardrails: strip URLs, shortcodes, paths, secrets, and jargon."""
    cleaned = _INSTAGRAM_URL_RE.sub("", text)
    cleaned = _SHORTCODE_LABEL_RE.sub("", cleaned)
    cleaned = _SECRET_RE.sub("[redacted]", cleaned)
    cleaned = _LOCAL_PATH_RE.sub("[local-path]", cleaned)
    cleaned = re.sub(r"\$([^$\n]{1,40})\$", r"\1", cleaned)
    bp = blueprint if blueprint is not None else load_blueprint()
    for pattern, replacement in _jargon_rules(bp):
        cleaned = pattern.sub(replacement, cleaned)

    for rid in sorted({str(item) for item in known_ids if item and len(str(item)) >= 4}, key=len, reverse=True):
        cleaned = re.sub(rf"\b{re.escape(rid)}\b", "", cleaned)

    # Clean up empty punctuation/parentheses left behind after stripping URLs/shortcodes.
    cleaned = re.sub(r"\(\s*[,;:\s]*\)", "", cleaned)
    cleaned = re.sub(r"\[\s*[,;:\s]*\]", "", cleaned)
    cleaned = re.sub(r"\s+([.,;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


class AgentError(RuntimeError):
    pass


def _read_dotenv_key(name="GEMINI_API_KEY"):
    env_path = Path(__file__).resolve().parent.parent / ".env"
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == name:
            return value.strip().strip('"').strip("'")
    return ""


def gemini_api_key(explicit=None):
    if explicit is not None:
        return explicit.strip() or None
    if "GEMINI_API_KEY" in os.environ and not os.environ["GEMINI_API_KEY"].strip().strip('"').strip("'"):
        return None
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = os.environ[name] if name in os.environ else _read_dotenv_key(name)
        cleaned = val.strip().strip('"').strip("'")
        if cleaned:
            return cleaned
    return None


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _call_gemini(payload, *, api_key, model=DEFAULT_MODEL, timeout=45):
    url = GEMINI_URL.format(model=model)
    body = json.dumps(payload).encode("utf-8")
    req = Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        detail = ""
        try:
            err = json.loads(exc.read().decode("utf-8"))
            detail = err.get("error", {}).get("message", "")
        except (OSError, ValueError):
            pass
        raise AgentError(f"Gemini API error ({exc.code}): {detail or exc.reason}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise AgentError(f"Could not reach Gemini API: {reason}") from exc
    except ValueError as exc:
        raise AgentError("Received an invalid JSON response from Gemini.") from exc


def _execute_tool(name, args, catalog, evidence, *, sources_map, missing_set, curated_state=None, ledger=None):
    args = args if isinstance(args, dict) else {}

    if name == "search_reels":
        raw_query = str(args.get("query", "")).strip()
        limit = max(1, min(int(args.get("limit") or 12), 20))
        collection_id = args.get("collection_id")
        filters = {"limit": limit, "saved_after": args.get("saved_after"), "saved_before": args.get("saved_before")}
        if isinstance(collection_id, int) and collection_id > 0:
            filters["collection_id"] = collection_id
        page = search(catalog, raw_query, **filters) if raw_query else catalog.browse(**filters)
        items = []
        for item in page["items"]:
            sources_map.setdefault(item["reel_id"], {
                "reel_id": item["reel_id"],
                "url": item["url"],
                "caption": (item.get("caption") or "")[:220],
                "collections": item.get("collections", []),
            })
            items.append({
                "reel_id": item["reel_id"],
                "url": item["url"],
                "caption": fix_mojibake(item.get("caption") or "")[:400],
                "collections": item.get("collections", []),
            })
        return {"total": page["total"], "items": items}

    if name == "get_reel_knowledge":
        raw_ids = args.get("reel_ids") or []
        reel_ids = list(dict.fromkeys(str(rid) for rid in raw_ids if isinstance(rid, str)))[:240]
        compact = len(reel_ids) > 12
        rows = []
        for start in range(0, len(reel_ids), 20):
            rows.extend(catalog.get_knowledge(reel_ids[start:start + 20]))
        enriched = []
        for row in rows:
            rid = row["reel_id"]
            clean_caption = fix_mojibake(row.get("caption") or "")
            sources_map.setdefault(rid, {
                "reel_id": rid,
                "url": row["url"],
                "caption": clean_caption[:220],
                "collections": row.get("collections", []),
            })
            report = evidence.report(rid)
            k = row["knowledge"]
            segments = report.get("segments") or k.get("segments") or []
            ocr = clean_ocr_text(report.get("ocr") or k.get("ocr_text") or "")
            state = report.get("state")
            if state == "needed" and not segments and not ocr:
                missing_set.add(rid)
            entry = {
                "reel_id": rid,
                "url": row["url"],
                "collections": row.get("collections", []),
                "caption": clean_caption[:320 if compact else 600],
                "evidence_state": state,
                "ocr_text": ocr[:240 if compact else 1200],
            }
            if ledger is not None:
                ledger.add(entry, row, report)
                if compact:
                    entry = {"reel_id": rid, "evidence": entry["evidence"][:1], "evidence_state": state}
            elif not segments and k.get("transcript_text"):
                entry["spoken_words"] = k["transcript_text"][:1200]
            elif compact:
                entry["spoken_words"] = " ".join(s.get("text", "") for s in segments)[:260]
            else:
                entry["segments"] = segments[:25]
            enriched.append(entry)
        return {"items": enriched}

    if name == "list_collections":
        origin = args.get("origin")
        if origin not in {"personal", "imported"}:
            origin = None
        return catalog.list_collections(limit=30, origin=origin)

    if name == "list_ideas":
        items = catalog.list_ideas(limit=50)
        q = str(args.get("query") or "").strip()
        if q:
            items = idea_matches(items, q)
        return {
            "items": [
                {"id": it["id"], "title": it.get("title"), "body": it["body"][:400], "sources": it.get("sources", [])}
                for it in items[:15]
            ]
        }

    if name == "filter_observatory_reels":
        raw_kept = args.get("kept_reel_ids") or []
        kept_ids = []
        seen = set()
        for rid in raw_kept:
            if isinstance(rid, str) and rid in sources_map and rid not in seen:
                seen.add(rid)
                kept_ids.append(rid)
        if curated_state is not None:
            curated_state["ids"] = kept_ids
        return {"kept_count": len(kept_ids), "kept_reel_ids": kept_ids, "status": "applied"}

    return {"error": f"Unknown tool: {name}"}


def _preload_context(catalog, evidence, *, scope, reel_ids, collection_id, sources_map, missing_set, ledger=None):
    """Preload active page data locally so Gemini can often answer in 1 round-trip."""
    if scope == "observatory" and reel_ids:
        return {
            "preloaded_reel_knowledge": _execute_tool(
                "get_reel_knowledge", {"reel_ids": reel_ids[:240]}, catalog, evidence,
                sources_map=sources_map, missing_set=missing_set, ledger=ledger,
            )
        }
    if scope == "ideas":
        return {
            "preloaded_ideas": _execute_tool(
                "list_ideas", {}, catalog, evidence,
                sources_map=sources_map, missing_set=missing_set,
            )
        }
    if scope == "archive" and collection_id:
        return {
            "preloaded_collection_reels": _execute_tool(
                "search_reels", {"query": "", "collection_id": collection_id, "limit": 12},
                catalog, evidence, sources_map=sources_map, missing_set=missing_set,
            )
        }
    return None


def _build_context_note(*, scope, reel_ids=None, collection_id=None, filters=None, preloaded=None):
    parts = [f"Active page scope: {scope}."]
    if reel_ids:
        parts.append(f"Retrieved/selected reel_ids in view: {', '.join(reel_ids[:20])}.")
    if collection_id:
        parts.append(f"Active collection_id: {collection_id}.")
    if isinstance(filters, dict) and filters:
        parts.append(f"Active search filters: {json.dumps(filters)}.")
    if preloaded:
        parts.append(
            "Relevant active data is preloaded below; answer directly from it unless you need additional reels/notes. "
            f"Preloaded context: {json.dumps(preloaded)}"
        )
    else:
        parts.append("Call tools to inspect the relevant reels or notes before answering.")
    return " ".join(parts)


def run_agent(catalog, evidence, *, prompt, scope="homepage", reel_ids=None, collection_id=None,
              filters=None, history=None, api_key=None, model=None, max_steps=5, caller=None, grounded=False):
    """Run a bounded Gemini tool-calling loop over the local ReelMind catalog and evidence."""
    key = gemini_api_key(api_key)
    if not key:
        raise AgentError("GEMINI_API_KEY is not configured.")

    model_name = (model or os.environ.get("REELMIND_GEMINI_MODEL") or DEFAULT_MODEL).strip()
    call_fn = caller or _call_gemini

    contents = []
    for turn in (history or [])[-6:]:
        if isinstance(turn, dict) and turn.get("q") and turn.get("a"):
            contents.append({"role": "user", "parts": [{"text": str(turn["q"])[:512]}]})
            contents.append({"role": "model", "parts": [{"text": str(turn["a"])[:2000]}]})

    sources_map = {}
    missing_set = set()
    tools_used = []
    curated_state = {"ids": None}
    ledger = Ledger(prompt) if grounded else None
    preloaded = _preload_context(
        catalog, evidence, scope=scope, reel_ids=reel_ids, collection_id=collection_id,
        sources_map=sources_map, missing_set=missing_set, ledger=ledger,
    )

    if grounded and preloaded:
        name = {"observatory": "get_reel_knowledge", "ideas": "list_ideas", "archive": "search_reels"}[scope]
        ledger.attach(name, next(iter(preloaded.values())))

    context_note = _build_context_note(
        scope=scope, reel_ids=reel_ids, collection_id=collection_id, filters=filters, preloaded=preloaded,
    )
    contents.append({"role": "user", "parts": [{"text": f"[{context_note}]\n\nUser question: {prompt}"}]})

    blueprint = load_blueprint()
    system_text = build_system_instruction(blueprint) + (INSTRUCTIONS if grounded else "")
    generation_config = blueprint.get("generation") or {}

    for _step in range(max_steps):
        payload = {
            "system_instruction": {"parts": [{"text": system_text}]},
            "contents": contents,
            "tools": [{"function_declarations": TOOL_DECLARATIONS}],
        }
        if generation_config:
            payload["generationConfig"] = generation_config
        if len(json.dumps(payload, ensure_ascii=False)) > 160000:
            raise AgentError("Evidence exceeds the context budget.")
        response = call_fn(payload, api_key=key, model=model_name)
        candidates = response.get("candidates") or []
        if not candidates:
            raise AgentError("Gemini returned no response candidates.")

        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        function_calls = [part["functionCall"] for part in parts if "functionCall" in part]

        if not function_calls:
            text = "\n".join(part["text"] for part in parts if "text" in part).strip()
            if not text:
                raise AgentError("Gemini returned an empty response.")
            known_ids = list(sources_map.keys()) + list(reel_ids or [])
            safe_text = _sanitize_answer(text, known_ids=known_ids, blueprint=blueprint) or "I could not safely summarize that response."
            out = {
                "mode": "agent",
                "model": model_name,
                "answer": safe_text,
                "sources": list(sources_map.values())[:12],
                "missing": sorted(missing_set),
                "tools_used": tools_used,
            }
            if grounded:
                def sanitize(value):
                    return _sanitize_answer(value, known_ids=known_ids, blueprint=blueprint)

                out.update(ledger.resolve(text, sanitize))
                cited = {claim["source"].get("reel_id") for claim in out["claims"]}
                if not cited:
                    out["excerpts"] = list(ledger.entries.values())[:3]
                out["sources"] = [source for rid, source in sources_map.items() if rid in cited]
            if curated_state["ids"] is not None:
                out["curated_reels"] = [sources_map[rid] for rid in curated_state["ids"] if rid in sources_map]
            return out

        contents.append({"role": "model", "parts": parts})
        response_parts = []
        if len(tools_used) + len(function_calls) > 8:
            raise AgentError("Tool call budget exhausted.")
        for fc in function_calls:
            if not isinstance(fc, dict) or not isinstance(fc.get("args", {}), dict):
                raise AgentError("Invalid tool request.")
            tool_name = fc.get("name", "")
            args = dict(fc.get("args", {}))
            if tool_name not in {tool["name"] for tool in TOOL_DECLARATIONS}:
                raise AgentError("Unknown tool.")
            if grounded:
                if scope == "ideas" and tool_name != "list_ideas":
                    raise AgentError("Choose a notes tool.")
                if scope != "ideas" and tool_name == "list_ideas":
                    raise AgentError("Open Ideas to read notes.")
                if scope == "observatory" and tool_name not in {"get_reel_knowledge", "filter_observatory_reels"}:
                    raise AgentError("Choose a tool for the selected reels.")
                if tool_name == "get_reel_knowledge":
                    ids = args.get("reel_ids")
                    if not isinstance(ids, list) or not all(isinstance(rid, str) and rid in sources_map for rid in ids):
                        raise AgentError("Retrieve reels before reading their evidence.")
                if tool_name == "search_reels":
                    if collection_id:
                        args["collection_id"] = collection_id
                    for field in ("saved_after", "saved_before"):
                        if (filters or {}).get(field):
                            args[field] = filters[field]
            tools_used.append(tool_name)
            result = _execute_tool(
                tool_name, args, catalog, evidence,
                sources_map=sources_map, missing_set=missing_set, curated_state=curated_state, ledger=ledger,
            )
            if grounded:
                ledger.attach(tool_name, result)
            response_parts.append({
                "functionResponse": {
                    "name": tool_name,
                    "response": result,
                }
            })
        contents.append({"role": "user", "parts": response_parts})

    raise AgentError("The agent reached its maximum tool-calling steps before finishing.")


def filter_relevant_reels(topic, items, catalog, evidence, *, api_key=None, model=None, caller=None):
    """Filter keyword-matched reels to those where `topic` is actually the main subject."""
    if not items or not topic:
        return items
    key = gemini_api_key(api_key)
    if not key:
        return items

    model_name = (model or os.environ.get("REELMIND_GEMINI_MODEL") or DEFAULT_MODEL).strip()
    call_fn = caller or _call_gemini

    candidates_in = items[:24]
    knowledge_by_id = {
        row["reel_id"]: row
        for row in catalog.get_knowledge([item["reel_id"] for item in candidates_in])
    }
    summaries = []
    for item in candidates_in:
        rid = item["reel_id"]
        row = knowledge_by_id.get(rid, {})
        report = evidence.report(rid)
        k = row.get("knowledge", {})
        ocr = report.get("ocr") or k.get("ocr_text") or ""
        transcript = k.get("transcript_text") or " ".join(s.get("text", "") for s in report.get("segments", []))
        summaries.append({
            "reel_id": rid,
            "collections": item.get("collections", []),
            "caption": (row.get("caption") or item.get("caption") or "")[:320],
            "on_screen_text": ocr[:240],
            "spoken_words": transcript[:320],
        })

    prompt = (
        f'Topic requested: "{topic}"\n\n'
        "Keep ONLY reels where this topic is the actual main subject or a core focus "
        "(based on collections, caption, on-screen text, and spoken words). "
        "EXCLUDE reels that only mention the word as a passing analogy, metaphor, joke, or side detail.\n\n"
        f"Candidates:\n{json.dumps(summaries)}\n\n"
        'Return JSON: {"relevant_ids": ["..."]} ordered best-first.'
    )
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
    }
    try:
        response = call_fn(payload, api_key=key, model=model_name)
        parts = ((response.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        raw_json = "\n".join(p["text"] for p in parts if "text" in p).strip()
        parsed = json.loads(raw_json)
        relevant_ids = parsed.get("relevant_ids")
        if not isinstance(relevant_ids, list):
            return items
    except (AgentError, ValueError, TypeError, KeyError):
        return items

    by_id = {item["reel_id"]: item for item in items}
    kept = []
    seen = set()
    for rid in relevant_ids:
        if isinstance(rid, str) and rid in by_id and rid not in seen:
            seen.add(rid)
            kept.append(by_id[rid])
    return kept
