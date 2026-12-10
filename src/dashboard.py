"""Loopback web UI over the same local catalog used by Codex."""

import json
import os
import re
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from src.agent import AgentError, filter_relevant_reels, gemini_api_key, run_agent
from src.catalog import LEARNING_CUES, CatalogError, local_catalog
from src.extractor import ExtractionError, WhisperTranscriber, extract_one
from src.media import MediaError
from src.parser import ExportError, default_exports, normalize_url, scan_exports
from src.roadmap import is_roadmap_request, learning_steps, roadmap_topic
from src.search_prompt import alternatives, interpret, matches_text, query_expression
from src.snapshot_exports import import_daily_exports
from src.study_context import EvidenceLibrary, REEL_ID, idea_matches


ASSETS = Path(__file__).with_name("dashboard_web")
STATIC = {
    "/": ("curiosity.html", "text/html; charset=utf-8"),
    **{route: ("study-inner.html", "text/html; charset=utf-8") for route in (
        "/archive", "/archive/collections", "/archive/collection", "/archive/post",
        "/observatory", "/ideas", "/search/progress", "/search", "/workspace",
    )},
    "/assets/curiosity.css": ("curiosity.css", "text/css; charset=utf-8"),
    "/assets/curiosity.js": ("curiosity.js", "text/javascript; charset=utf-8"),
    **{f"/assets/{name}.js": (f"{name}.js", "text/javascript; charset=utf-8") for name in (
        "study-pages", "study-common", "study-archive", "study-evidence", "study-prompt", "study-ask", "living-window",
    )},
    "/assets/style.css": ("style.css", "text/css; charset=utf-8"),
    "/assets/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/assets/icons.svg": ("icons.svg", "image/svg+xml"),
    "/assets/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
CONTENT_POLICY = ("default-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; "
                  "frame-ancestors 'none'; form-action 'self'")


def clean_name(value):
    return value.strip().strip('"“”\'').strip()


def search_context(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for field, limit in (("query", 512), ("saved_after", 10), ("saved_before", 10)):
        text = value.get(field)
        if isinstance(text, str) and 0 < len(text) <= limit:
            result[field] = text
    collection_id = value.get("collection_id")
    if type(collection_id) is int and 0 < collection_id < 2**63:
        result["collection_id"] = collection_id
    return result


def fix_mojibake(text):
    if not text or ("â€" not in text and "Ã" not in text):
        return text
    for encoding in ("cp1252", "latin1"):
        try:
            return text.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    for bad, good in (("â€œ", "“"), ("â€\x9d", "”"), ("â€™", "’"), ("â€˜", "‘"), ("â€“", "–"), ("â€”", "—"), ("â€", "”")):
        text = text.replace(bad, good)
    return text


def excerpt(caption, query=None):
    if not caption:
        return None
    text = " ".join(fix_mojibake(caption).split())
    match = None
    if query:
        terms = re.findall(r"[^\W_]+", query)
        if terms:
            match = re.search(r"\b(?:" + "|".join(map(re.escape, terms)) + r")\b", text, re.IGNORECASE)
    start = max(0, match.start() - 54) if match and match.start() > 140 else 0
    if start and (space := text.find(" ", start, match.start())) >= 0:
        start = space + 1
    end = min(len(text), start + 220)
    if end < len(text) and (space := text.rfind(" ", max(start + 150, match.end() if match else 0), end)) >= 0:
        end = space
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def date_filters(prompt, today):
    start = end = None
    month = today.replace(day=1)
    week = today - timedelta(days=today.weekday())
    periods = {
        "this month": (month, today + timedelta(days=1)),
        "last month": ((month - timedelta(days=1)).replace(day=1), month),
        "this week": (week, today + timedelta(days=1)),
        "last week": (week - timedelta(days=7), week),
        "today": (today, today + timedelta(days=1)),
        "yesterday": (today - timedelta(days=1), today),
    }
    period = re.search(r"(?:\s+|^)(this month|last month|this week|last week|today|yesterday|last \d{1,3} days)$", prompt, re.I)
    if period:
        label = period[1].lower()
        if label in periods:
            start, end = periods[label]
        else:
            start = today - timedelta(days=max(1, int(label.split()[1])) - 1)
            end = today + timedelta(days=1)
        prompt = prompt[:period.start()].strip()
    for match in re.finditer(r"\b(after|since|before|on) (\d{4}-\d{2}-\d{2})\b", prompt, re.I):
        try:
            value = date.fromisoformat(match[2])
        except ValueError:
            raise CatalogError("That date is invalid. Use YYYY-MM-DD.") from None
        mode = match[1].lower()
        if mode != "before":
            start = value
        if mode in ("before", "on"):
            end = value if mode == "before" else value + timedelta(days=1)
    prompt = re.sub(r"\b(?:after|since|before|on) \d{4}-\d{2}-\d{2}\b", "", prompt, flags=re.I).strip()
    fields = {}
    if start:
        fields["saved_after"] = start.isoformat()
    if end:
        fields["saved_before"] = end.isoformat()
    return prompt, fields


class Dashboard:
    def __init__(self, catalog, raw, *, collections_path=None, exports_dir=None, evidence_dir=None,
                 cookies_path=None):
        self.catalog = catalog
        self.raw = raw
        self.collections_path = collections_path
        self.exports_dir = exports_dir
        self.cookies_path = cookies_path
        self.evidence = EvidenceLibrary(evidence_dir or catalog.root.parent / "evidence")
        self.import_problem = None
        self._collections_revision = None
        self._daily_export_files = 0
        self._next_daily_check = 0
        self._import_lock = Lock()
        self._analysis_lock = Lock()
        self._analysis_jobs = {}
        self._analysis_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reelmind-analyze")
        self._transcriber = WhisperTranscriber("base")
        with catalog.connect(create=True):
            pass

    def _resolve_cookies(self):
        if self.cookies_path is not None:
            candidate = Path(self.cookies_path).expanduser()
            if candidate.is_file():
                return candidate
        env_cookies = os.environ.get("REELMIND_COOKIES_FILE")
        if env_cookies:
            candidate = Path(env_cookies).expanduser()
            if candidate.is_file():
                return candidate
        default_cookies = self.raw.parent / "private" / "cookies.txt"
        return default_cookies if default_cookies.is_file() else None

    @staticmethod
    def _job_snapshot(job):
        end = job.get("finished_at") or monotonic()
        return {
            "reel_id": job["reel_id"],
            "status": job["status"],
            "stage": job["stage"],
            "message": job["message"],
            "elapsed_s": round(max(0.0, end - job["started_at"]), 1),
            "error": job.get("error"),
        }

    def _run_analysis_job(self, post):
        reel_id = post["reel_id"]

        def on_stage(stage, message):
            with self._analysis_lock:
                job = self._analysis_jobs.get(reel_id)
                if job and job["status"] == "running":
                    job["stage"] = stage
                    job["message"] = message

        try:
            extract_one(
                self.catalog,
                post,
                evidence_dir=self.evidence.root,
                transcriber=self._transcriber,
                cookies=self._resolve_cookies(),
                on_stage=on_stage,
            )
        except (MediaError, ExtractionError, CatalogError, OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
            message = str(exc) or "Reel analysis failed."
            try:
                self.catalog.save_knowledge(reel_id, status="failed", error=message)
            except (CatalogError, OSError, sqlite3.Error):
                pass
            with self._analysis_lock:
                job = self._analysis_jobs.get(reel_id)
                if job:
                    job["status"] = "failed"
                    job["stage"] = "failed"
                    job["message"] = message
                    job["error"] = message
                    job["finished_at"] = monotonic()
            return

        with self._analysis_lock:
            job = self._analysis_jobs.get(reel_id)
            if job:
                job["status"] = "completed"
                job["stage"] = "ready"
                job["message"] = "Analysis is ready."
                job["error"] = None
                job["finished_at"] = monotonic()

    def analysis_status(self, reel_id):
        if self.known_reel(reel_id) is None:
            return None
        with self._analysis_lock:
            job = self._analysis_jobs.get(reel_id)
            if job is not None:
                return self._job_snapshot(job)
        state = self.evidence.report(reel_id)["state"]
        if state == "ready":
            return {"reel_id": reel_id, "status": "completed", "stage": "ready",
                    "message": "Analysis is ready.", "elapsed_s": 0.0, "error": None}
        return {"reel_id": reel_id, "status": "idle", "stage": "idle",
                "message": "Analysis is needed for this reel.", "elapsed_s": 0.0, "error": None}

    def start_analysis(self, reel_id):
        post = self.known_reel(reel_id)
        if post is None:
            return None
        if self.evidence.report(reel_id)["state"] == "ready":
            return {"reel_id": reel_id, "status": "completed", "stage": "ready",
                    "message": "Analysis is ready.", "elapsed_s": 0.0, "error": None}
        with self._analysis_lock:
            existing = self._analysis_jobs.get(reel_id)
            if existing is not None and existing["status"] == "running":
                return self._job_snapshot(existing)
            job = {
                "reel_id": reel_id,
                "status": "running",
                "stage": "queued",
                "message": "Queued for analysis…",
                "started_at": monotonic(),
                "finished_at": None,
                "error": None,
            }
            self._analysis_jobs[reel_id] = job
            self._analysis_pool.submit(self._run_analysis_job, post)
            return self._job_snapshot(job)

    def import_exports(self, *, only_if_changed=False):
        with self._import_lock:
            if self.exports_dir is not None:
                now = monotonic()
                if only_if_changed and now < self._next_daily_check:
                    return
                self._next_daily_check = now + 30
                result, self.import_problem, self._daily_export_files = import_daily_exports(self.catalog, self.exports_dir)
                return result
            revision = None
            if self.collections_path is not None:
                try:
                    file_stat = self.collections_path.stat()
                except OSError:
                    raise ExportError("The linked collections file is unavailable. Check its path and Drive sync.") from None
                revision = (file_stat.st_dev, file_stat.st_ino, file_stat.st_mtime_ns, file_stat.st_size)
                if only_if_changed and revision == self._collections_revision:
                    self.import_problem = None
                    return
            paths = default_exports(self.raw, self.collections_path)
            if not paths:
                raise CatalogError("Put saved_posts.json or saved_collections.json in data/raw/ first.")
            result = self.catalog.import_manifest(scan_exports(paths, include_captions=True))
            self._collections_revision = revision
            self.import_problem = None
            return result

    def refresh_linked_exports(self):
        if self.collections_path is not None or self.exports_dir is not None:
            try:
                self.import_exports(only_if_changed=True)
            except (CatalogError, ExportError, OSError, sqlite3.Error, ValueError, RecursionError):
                self.import_problem = "The linked collections file could not be refreshed. The existing catalog is still available."

    def state(self):
        files = (self._daily_export_files if self.exports_dir is not None
                 else len(default_exports(self.raw, self.collections_path)))
        return {**self.catalog.dashboard_overview(), "recent": self.posts(limit=4)["items"],
                "export_files": files, "import_problem": self.import_problem}

    def posts(self, *, query=None, **filters):
        page = self.matches(query=query, **filters)
        for item in page["items"]:
            item["caption"] = excerpt(item["caption"], page.get("search", {}).get("topic") if query else None)
        return page

    def matches(self, *, query=None, **filters):
        if query is None:
            return self.catalog.browse(**filters)

        link = normalize_url(re.sub(r"^(?:show|find|open)(?: me)?\s+", "", query, flags=re.I))
        if link:
            page = self.catalog.browse(reel_id=link[0], **filters)
            return {**page, "search": {"topic": "the Instagram link", "learning": False, "related": False}}

        words, learning = interpret(query)
        if not words:
            raise CatalogError("Tell ReelMind what you want to find, such as AI agents or video editing.")
        topic = " ".join(words)
        groups = tuple(dict.fromkeys(alternatives(word) for word in words))
        page = self.catalog.browse(match=query_expression(groups, " AND "), learning=learning, **filters)
        related = False
        if not page["total"] and len(groups) > 1:
            focused = tuple(group for group in groups if "artificial intelligence" not in group) or groups
            page = self.catalog.browse(match=query_expression(focused, " OR "), learning=learning, **filters)
            related = bool(page["total"])

        for item in page["items"]:
            if item.get("caption"):
                item["caption"] = fix_mojibake(item["caption"])
            caption = item["caption"] or ""
            cue = next((word for word in LEARNING_CUES if word in caption.casefold()), None) if learning else None
            if matches_text(groups, caption):
                item["match_reason"] = f"Caption match, mentions {cue}" if cue else "Caption match"
                item["_field_rank"] = 0
            elif matches_text(groups, " ".join(item["collections"])):
                item["match_reason"] = "Collection name match"
                item["_field_rank"] = 0
            else:
                item["match_reason"] = "Indexed metadata match"
                item["_field_rank"] = 1
        if not learning:
            page["items"].sort(key=lambda it: it.get("_field_rank", 1))
        for item in page["items"]:
            item.pop("_field_rank", None)
        return {**page, "search": {"topic": topic, "learning": learning, "related": related}}

    def roadmap(self, prompt, context):
        scope = search_context(context)
        topic = roadmap_topic(prompt)
        # Explicit references to the previous results keep their original search filters.
        references_previous = re.search(r"\b(?:based on|from|using)\s+(?:the|these|those|my|your)\b", prompt, re.I)
        if topic and (not scope or not references_previous):
            previous = interpret(scope.get("query", ""))[0]
            requested = interpret(topic)[0]
            if [word.casefold() for word in requested] != [word.casefold() for word in previous]:
                scope = {"query": topic}
        if not scope:
            return {"kind": "message", "title": "Choose a topic for the roadmap",
                    "summary": "Search for a topic first, then ask for a roadmap based on those reels."}

        page = self.matches(**scope, limit=80)
        searched_topic = page.get("search", {}).get("topic")
        title = f"Learning roadmap for {searched_topic}" if searched_topic else "Learning roadmap from your results"
        steps = learning_steps(page["items"], excerpt)
        if not steps:
            return {"kind": "message", "title": "More source material is needed",
                    "summary": "The matching captions did not give enough guidance to sequence the reels. Try a narrower learning topic."}

        reviewed = sum(bool(item["caption"]) for item in page["items"])
        summary = (f"Built from {reviewed:,} captions in your {page['total']:,}-result search. "
                   "Each step has a suggested practice task and a supporting reel.")
        if page.get("search", {}).get("related"):
            summary += " Your search matched related terms, so check each source for fit."
        return {"kind": "roadmap", "title": title, "summary": summary, "steps": steps, "filters": scope}

    def collection(self, name, *, personal=False):
        cursor = 0
        hits = []
        while cursor is not None:
            page = self.catalog.list_collections(cursor=cursor, limit=50, origin="personal" if personal else None)
            hits.extend(item for item in page["items"] if (item["name"] or "").casefold() == name.casefold())
            cursor = page["next_cursor"]
        if len(hits) != 1:
            if hits:
                raise CatalogError("Several collections share that name. Choose one from Collections.")
            raise CatalogError("That collection could not be found. Choose a name from Collections.")
        return hits[0]

    def ask(self, prompt, today=None, context=None):
        prompt = re.sub(r"^please\s+", "", prompt.strip().rstrip("?"), flags=re.I).strip()
        if not prompt:
            raise CatalogError("Enter a question about your saved posts.")
        create = re.fullmatch(r"(?:create|make)\s+(?:a\s+)?(?:new\s+)?collection\s+(?:(?:called|named)\s+)?(.+)", prompt, re.I)
        if create:
            result = self.catalog.create_collection(clean_name(create[1]))
            collection = result["collection"]
            summary = "The collection is ready for saved posts." if result["created"] else "This personal collection already exists."
            return {"kind": "collections", "title": collection["name"], "summary": summary, "items": [collection]}

        change = re.fullmatch(r"(?:(add)\s+(\S+)\s+to|(remove)\s+(\S+)\s+from)\s+(?:(?:my\s+)?collection\s+)?(.+)", prompt, re.I)
        if change:
            reel_id = clean_name(change[2] or change[4])
            link = normalize_url(reel_id)
            collection = self.collection(clean_name(change[5]), personal=True)
            result = self.catalog.change_membership(collection["collection_id"], link[0] if link else reel_id, add=bool(change[1]))
            position = "in" if result["in_collection"] else "outside"
            return {"kind": "message", "title": "Collection updated" if result["changed"] else "Collection checked",
                    "summary": f"The post is {position} “{collection['name']}”."}

        if re.fullmatch(r"(?:(?:show|list)(?: me)? (?:my |the )?)?(?:top |largest )?collections|which collections have the most posts", prompt, re.I):
            state = self.catalog.dashboard_overview()
            return {"kind": "collections", "title": "Your collections",
                    "summary": f"{state['collections']:,} collections in your library. Here are the largest by post count.",
                    "items": state["top_collections"]}
        if re.match(r"how many (?:saved )?(?:reels|posts)(?: have i saved| do i have)?$", prompt, re.I):
            state = self.catalog.dashboard_overview()
            return {"kind": "message", "title": f"{state['posts']:,} saved posts",
                    "summary": f"{state['captions']:,} have searchable captions and your library has {state['collections']:,} collections."}

        if is_roadmap_request(prompt):
            return self.roadmap(prompt, context)

        return self.archive_search(prompt, today)

    def archive_search(self, prompt, today=None, *, collection_id=None):
        prompt = prompt.strip().rstrip("?").strip()
        filters = {"collection_id": collection_id} if collection_id is not None else {}
        collection = re.search(r"(?:^|\s)in (?:my |the )?collection\s+(.+)$", prompt, re.I)
        collection = collection or re.search(r'\sin (["“].+["”])$', prompt, re.I)
        direct = re.fullmatch(r"(?:show|list|open)(?: me)? (?:my |the )?(.+?) collection", prompt, re.I)
        if collection_id is None and (collection or direct):
            name = clean_name((collection or direct)[1])
            filters["collection_id"] = self.collection(name)["collection_id"]
            prompt = prompt[:collection.start()].strip() if collection else ""
        else:
            name = None
        prompt, dates = date_filters(prompt, today or date.today())
        filters.update(dates)
        if not re.fullmatch(r"(?:what did i save(?: recently)?|(?:(?:show|list|browse|find)(?: me)? )?(?:my )?(?:recent |latest )?(?:saved )?(?:posts|reels|saves)|recently|latest|recent)?", prompt, re.I):
            filters["query"] = clean_name(prompt)
        page = self.posts(**filters)
        search = page.get("search")
        if search and filters.get("query") and search.get("topic") != "the Instagram link" and page["items"] and gemini_api_key():
            candidates = self.matches(**filters, limit=24)["items"]
            filtered = filter_relevant_reels(search["topic"], candidates, self.catalog, self.evidence)
            for item in filtered:
                item["caption"] = excerpt(item["caption"], search["topic"])
            page["items"] = filtered
            page["total"] = len(filtered)
            page["captioned"] = sum(bool(item.get("caption")) for item in filtered)
            page["next_offset"] = None
        count = page["total"]
        title = f"{count:,} {'match' if count == 1 else 'matches'}" if filters else "Latest saves"
        scope = f" in “{name}”" if name else ""
        if search:
            topic = search["topic"]
            if not count:
                title = "No close matches"
                summary = f'The indexed captions, collections, and post IDs returned no match for “{topic}”{scope}. Try a shorter topic or another collection.'
            elif search["related"]:
                title = "Related results"
                summary = f'Found {count:,} posts matching some of the terms in “{topic}”{scope}. Check the captions below for a fit.'
            else:
                unit = "saved post" if count == 1 else "saved posts"
                summary = f'Found {count:,} {unit} matching “{topic}”{scope} in your library.'
                names = Counter(group for item in page["items"] for group in item["collections"])
                if names and not name:
                    examples = ", ".join(f'“{group}”' for group, _ in names.most_common(2))
                    summary += f" The first results include {examples}."
            if count and search["learning"]:
                summary += " Captions that mention tutorials, beginner material, or walkthroughs appear first."
        elif dates:
            summary = f'{count:,} saved posts{scope} in that date range. {page["captioned"]:,} have a caption available.'
        else:
            summary = f'{count:,} saved posts{scope}. {page["captioned"]:,} have a caption available.'
        return {"kind": "posts", "title": title, "summary": summary, "filters": filters, **page}

    def known_reel(self, reel_id):
        if not isinstance(reel_id, str) or not REEL_ID.fullmatch(reel_id):
            raise CatalogError("Choose a saved reel.")
        return self.catalog.get(reel_id)

    def scoped_prompt(self, data):
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 512:
            raise CatalogError("Enter a request of up to 512 characters.")
        prompt = prompt.strip()
        scope = data.get("scope")
        if scope == "archive":
            collection = data.get("collection_id")
            if collection is not None and (type(collection) is not int or collection < 1):
                raise CatalogError("Choose a valid collection.")
            return self.archive_search(prompt, collection_id=collection)
        if scope == "observatory":
            ids = data.get("reel_ids", [])
            if not isinstance(ids, list) or len(ids) > 60 or any(
                not isinstance(reel_id, str) or not REEL_ID.fullmatch(reel_id) for reel_id in ids
            ):
                raise CatalogError("Choose up to 60 retrieved reels.")
            posts = [post for reel_id in dict.fromkeys(ids) if (post := self.known_reel(reel_id))]
            return self.evidence.ask(prompt, posts)
        if scope == "ideas":
            save = re.fullmatch(r"(?:note|(?:save|keep|add|take)(?: (?:a|this))? note)\s*:\s*(.+)", prompt, re.I | re.S)
            if save:
                return {"title": "Note saved", "summary": "Your note is in Ideas.",
                        "saved": self.catalog.keep_idea(save[1])}
            offset = data.get("offset", 0)
            if type(offset) is not int or offset < 0:
                raise CatalogError("Choose a valid page of notes.")
            matches = idea_matches(self.catalog.list_ideas(limit=-1), prompt)
            curate = re.search(r"\b(summarize|curate|compare|checklist|analyze|key points)\b", prompt, re.I)
            highlights = [{"id": item["id"], "text": re.split(r"\n+|(?<=[.!?])\s+", item["body"], maxsplit=1)[0][:300]}
                          for item in matches[:8]] if curate else []
            return {"title": "Notes from Ideas" if matches else "No matching notes",
                    "summary": f"{len(matches):,} matching saved entries." if matches else
                    "Save a note or try a term you used in the journal.",
                    "items": matches[offset:offset + 100],
                    "next_offset": offset + 100 if offset + 100 < len(matches) else None,
                    "highlights": highlights}
        raise CatalogError("Choose a supported page scope.")

    def agent_ask(self, data):
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 512:
            raise CatalogError("Enter a request of up to 512 characters.")
        prompt = prompt.strip()
        scope = data.get("scope") or "homepage"
        if scope not in {"homepage", "archive", "observatory", "ideas"}:
            raise CatalogError("Choose a supported page scope.")

        if scope == "ideas" and re.fullmatch(r"(?:note|(?:save|keep|add|take)(?: (?:a|this))? note)\s*:\s*(.+)", prompt, re.I | re.S):
            return {"mode": "fallback", "result": self.scoped_prompt(data)}

        if not gemini_api_key():
            if scope == "homepage":
                result = self.ask(prompt, context=data.get("filters"))
            else:
                result = self.scoped_prompt(data)
            return {"mode": "fallback", "result": result}

        raw_ids = data.get("reel_ids") or []
        if not isinstance(raw_ids, list) or len(raw_ids) > 60 or any(
            not isinstance(rid, str) or not REEL_ID.fullmatch(rid) for rid in raw_ids
        ):
            raise CatalogError("Choose up to 60 retrieved reels.")
        collection_id = data.get("collection_id")
        if collection_id is not None and (type(collection_id) is not int or collection_id < 1):
            raise CatalogError("Choose a valid collection.")

        filters = search_context(data.get("filters"))
        reel_ids = list(dict.fromkeys(raw_ids))
        if scope == "observatory" and filters and len(reel_ids) != 1 and not data.get("curated"):
            full_ids = [item["reel_id"] for item in self.matches(**filters, limit=60)["items"]]
            if full_ids:
                reel_ids = list(dict.fromkeys([*reel_ids, *full_ids]))[:60]

        return run_agent(
            self.catalog,
            self.evidence,
            prompt=prompt,
            scope=scope,
            reel_ids=reel_ids,
            collection_id=collection_id,
            filters=filters,
            history=data.get("history") if isinstance(data.get("history"), list) else None,
        )


def make_handler(dashboard):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format, *args):
            pass  # Requests can contain private search terms.

        def send_data(self, status, payload, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CONTENT_POLICY)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def send_json(self, payload, status=200):
            self.send_data(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

        def dispatch(self, post=False):
            port = self.server.server_port
            hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") not in hosts or (origin and origin not in {f"http://{host}" for host in hosts}):
                self.send_json({"error": "Open ReelMind from the local address printed in the terminal."}, 403)
                return
            try:
                path = urlsplit(self.path)
                if not post and path.path in STATIC:
                    file, mime = STATIC[path.path]
                    self.send_data(200, (ASSETS / file).read_bytes(), mime)
                    return
                if post:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 32768 or self.headers.get_content_type() != "application/json":
                        raise CatalogError("Send a valid dashboard request.")
                    data = json.loads(self.rfile.read(length))
                    if not isinstance(data, dict):
                        raise CatalogError("Send a valid dashboard request.")
                    if path.path == "/api/ask" and isinstance(data.get("prompt"), str) and len(data["prompt"]) <= 512:
                        dashboard.refresh_linked_exports()
                        self.send_json(dashboard.ask(data["prompt"], context=data.get("context")))
                        return
                    if path.path == "/api/import":
                        self.send_json(dashboard.import_exports())
                        return
                    if path.path == "/api/study":
                        if data.get("scope") == "archive":
                            dashboard.refresh_linked_exports()
                        self.send_json(dashboard.scoped_prompt(data))
                        return
                    if path.path == "/api/agent":
                        if data.get("scope") in {"homepage", "archive"}:
                            dashboard.refresh_linked_exports()
                        self.send_json(dashboard.agent_ask(data))
                        return
                    if path.path == "/api/ideas":
                        self.send_json(dashboard.catalog.keep_idea(
                            data.get("body"), title=data.get("title"), sources=data.get("sources", []),
                        ), 201)
                        return
                    if path.path == "/api/analyze":
                        reel = dashboard.known_reel(data.get("reel_id"))
                        if reel is None:
                            self.send_json({"error": "This reel is not in the saved catalog."}, 404)
                        else:
                            result = dashboard.start_analysis(reel["reel_id"])
                            self.send_json(result, 200 if result["status"] == "completed" else 202)
                        return
                    if path.path == "/api/membership" and type(data.get("add")) is bool:
                        reel_id = data.get("reel_id", "")
                        if not isinstance(reel_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", reel_id):
                            raise CatalogError("Choose a saved post first.")
                        self.send_json(dashboard.catalog.change_membership(int(data.get("collection_id", 0)), reel_id, add=data["add"]))
                        return
                else:
                    args = {key: values[0] for key, values in parse_qs(path.query).items()}
                    if path.path == "/api/analyze":
                        reel = dashboard.known_reel(args.get("reel_id"))
                        if reel is None:
                            self.send_json({"error": "This reel is not in the saved catalog."}, 404)
                        else:
                            self.send_json(dashboard.analysis_status(reel["reel_id"]))
                        return
                    if path.path in {"/api/evidence", "/api/evidence/frame"}:
                        reel = dashboard.known_reel(args.get("reel_id"))
                        if reel is None:
                            self.send_json({"error": "This reel is not in the saved catalog."}, 404)
                        elif path.path == "/api/evidence":
                            report = dashboard.evidence.report(reel["reel_id"])
                            if report.get("frame"):
                                report["frame"] = {"at_s": report["frame"]["at_s"],
                                                   "url": "/api/evidence/frame?reel_id=" + reel["reel_id"]}
                            report["analysis"] = dashboard.analysis_status(reel["reel_id"])
                            self.send_json(report)
                        else:
                            frame = dashboard.evidence.frame(reel["reel_id"])
                            if frame is None:
                                self.send_json({"error": "The evidence frame is unavailable."}, 404)
                            else:
                                data, mime = frame
                                self.send_data(200, data, mime)
                        return
                    if path.path in {"/api/state", "/api/posts", "/api/collections"}:
                        dashboard.refresh_linked_exports()
                    if path.path == "/api/state":
                        self.send_json(dashboard.state())
                        return
                    if path.path == "/api/ideas":
                        self.send_json({"items": dashboard.catalog.list_ideas()})
                        return
                    if path.path == "/api/posts":
                        filters = {key: args[key] for key in ("query", "saved_after", "saved_before") if key in args}
                        if "collection_id" in args:
                            filters["collection_id"] = int(args["collection_id"])
                        self.send_json(dashboard.posts(offset=max(0, int(args.get("offset", 0))), **filters))
                        return
                    if path.path == "/api/collections":
                        origin = args.get("origin")
                        self.send_json(dashboard.catalog.list_collections(cursor=max(0, int(args.get("cursor", 0))),
                                                                         origin=origin if origin in {"personal", "imported"} else None))
                        return
                self.send_json({"error": "That dashboard action could not be found."}, 404)
            except (CatalogError, ExportError, AgentError) as exc:
                self.send_json({"error": str(exc)}, 400)
            except (ValueError, TypeError, OverflowError, RecursionError):
                self.send_json({"error": "Check the search or operation and try again."}, 400)
            except (OSError, sqlite3.Error):
                self.send_json({"error": "ReelMind could not read or update the local library."}, 500)

        def do_GET(self):
            self.dispatch()

        def do_POST(self):
            try:
                self.dispatch(post=True)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


def serve_dashboard(raw, catalog_dir, port, *, collections_path=None, exports_dir=None, evidence_dir=None):
    dashboard = Dashboard(local_catalog(catalog_dir), raw, collections_path=collections_path,
                          exports_dir=exports_dir, evidence_dir=evidence_dir)
    if exports_dir is not None or default_exports(raw, collections_path):
        try:
            dashboard.import_exports()
        except (CatalogError, ExportError, OSError, sqlite3.Error, ValueError, RecursionError):
            dashboard.import_problem = "The exports could not be refreshed. The existing catalog is still available."
    with ThreadingHTTPServer(("127.0.0.1", port), make_handler(dashboard)) as server:
        dashboard._analysis_pool.submit(dashboard._transcriber.warmup)
        print(f"ReelMind dashboard: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            dashboard._analysis_pool.shutdown(wait=False)
