"""Account-local catalog for imported Instagram metadata."""

import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timezone


SCHEMA = """
CREATE TABLE IF NOT EXISTS reels (
    id INTEGER PRIMARY KEY,
    shortcode TEXT NOT NULL UNIQUE,
    url TEXT NOT NULL,
    saved_timestamp INTEGER
);
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY,
    source_key TEXT NOT NULL UNIQUE,
    name TEXT,
    name_key TEXT
);
CREATE TABLE IF NOT EXISTS memberships (
    reel_id INTEGER NOT NULL REFERENCES reels(id),
    collection_id INTEGER NOT NULL REFERENCES collections(id),
    PRIMARY KEY (reel_id, collection_id)
);
CREATE TABLE IF NOT EXISTS reel_captions (
    reel_id INTEGER PRIMARY KEY REFERENCES reels(id),
    caption TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS export_imports (
    source_key TEXT PRIMARY KEY,
    revision TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ideas (
    id INTEGER PRIMARY KEY,
    body TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS idea_discoveries (
    idea_id INTEGER PRIMARY KEY REFERENCES ideas(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    sources TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reel_knowledge (
    reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    transcript_text TEXT NOT NULL DEFAULT '',
    ocr_text TEXT NOT NULL DEFAULT '',
    frame_count INTEGER NOT NULL DEFAULT 0,
    duration_s REAL,
    drive_id TEXT,
    error TEXT,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS reel_segments (
    id INTEGER PRIMARY KEY,
    reel_id INTEGER NOT NULL REFERENCES reels(id) ON DELETE CASCADE,
    start_s REAL NOT NULL,
    end_s REAL NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reel_segments_by_reel ON reel_segments (reel_id, start_s);
CREATE INDEX IF NOT EXISTS collection_names ON collections (name_key);
CREATE TABLE IF NOT EXISTS recall_version (
    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL
);
INSERT OR IGNORE INTO recall_version VALUES(1,0);
CREATE TABLE IF NOT EXISTS recall_index_state (
    id INTEGER PRIMARY KEY CHECK(id=1), concepts INTEGER, model TEXT
);
INSERT OR IGNORE INTO recall_index_state(id) VALUES(1);
CREATE TABLE IF NOT EXISTS recall_feedback (
    query TEXT NOT NULL, reel_id INTEGER NOT NULL REFERENCES reels(id) ON DELETE CASCADE,
    vote INTEGER NOT NULL CHECK(vote IN (-1,1)), updated INTEGER NOT NULL,
    PRIMARY KEY(query,reel_id)
);
CREATE INDEX IF NOT EXISTS recent_votes ON recall_feedback(vote, updated DESC);
CREATE TABLE IF NOT EXISTS recall_vectors (
    reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
    model TEXT NOT NULL, vectors BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS recall_concepts (
    reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
    labels TEXT NOT NULL, version INTEGER NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS reel_search USING fts5(terms);
"""

# Imported collections use JSON-array source keys. Personal collections occupy their own namespace.
PERSONAL_PREFIX = "personal:"
LEARNING_CUES = ("tutorial", "beginner", "walkthrough", "getting started", "step by step", "step-by-step", "fundamentals", "crash course")


class CatalogError(ValueError):
    pass


def local_catalog(root):
    return Catalog(root, "local", "codex")


def date_bound(value):
    try:
        boundary = date.fromisoformat(value)
        if value != boundary.isoformat():
            raise ValueError
    except ValueError:
        raise CatalogError("Use a date in YYYY-MM-DD format.") from None
    return int(datetime.combine(boundary, time.min, timezone.utc).timestamp())


class Catalog:
    def __init__(self, root, issuer, subject):
        key = hashlib.sha256(json.dumps([issuer, subject]).encode()).hexdigest()
        self.root = root
        self.path = root / f"{key}.sqlite3"

    @contextmanager
    def connect(self, *, create=False):
        if create:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.path.touch(mode=0o600, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            if create:
                db.execute("PRAGMA journal_mode = WAL")
                db.executescript(SCHEMA)
            yield db

    def imported_export_revisions(self):
        with self.connect(create=True) as db:
            return dict(db.execute("SELECT source_key, revision FROM export_imports"))

    def list_ideas(self, *, limit=100):
        with self.connect() as db:
            rows = db.execute("""
                SELECT id, body, created_at, title, sources FROM ideas
                LEFT JOIN idea_discoveries ON idea_id = id ORDER BY id DESC LIMIT ?
            """, (limit,))
            return [{**dict(row), "sources": json.loads(row["sources"]) if row["sources"] else []}
                    for row in rows]

    def keep_idea(self, body, *, title=None, sources=(), deduplicate=False):
        if not isinstance(body, str) or not 0 < len(body.strip()) <= 2000:
            raise CatalogError("Enter text of up to 2,000 characters.")
        if not isinstance(sources, (list, tuple)) or len(sources) > 6 or any(
            not isinstance(url, str) or not re.fullmatch(
                r"https://www\.instagram\.com/(?:reel|p|tv)/[A-Za-z0-9_-]{1,128}/", url,
            ) for url in sources
        ):
            raise CatalogError("Choose up to six saved Instagram sources.")
        if title is not None and (not isinstance(title, str) or not 0 < len(title.strip()) <= 160):
            raise CatalogError("Enter a discovery title of up to 160 characters.")
        if sources and title is None:
            raise CatalogError("A discovery title is required when saving sources.")
        body = body.strip()
        created_at = int(datetime.now(timezone.utc).timestamp())
        with self.connect() as db, db:
            if deduplicate and title:
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute("""
                    SELECT id, created_at FROM ideas JOIN idea_discoveries ON idea_id=id
                    WHERE body=? AND title=? AND sources=? LIMIT 1
                """, (body, title.strip(), json.dumps(sources))).fetchone()
                if existing:
                    return {**dict(existing), "body": body, "title": title.strip(), "sources": list(sources)}
            row = db.execute("INSERT INTO ideas (body, created_at) VALUES (?, ?)", (body, created_at))
            if title is not None:
                title = title.strip()
                db.execute("INSERT INTO idea_discoveries VALUES (?, ?, ?)",
                           (row.lastrowid, title, json.dumps(sources)))
            return {"id": row.lastrowid, "body": body, "created_at": created_at,
                    "title": title, "sources": list(sources)}

    def import_manifest(self, manifest, *, export_revision=None):
        posts = manifest["posts"]
        collections = manifest["collections"]
        with self.connect(create=True) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if export_revision is not None and db.execute(
                "SELECT 1 FROM export_imports WHERE source_key = ? AND revision = ?", export_revision,
            ).fetchone():
                return None
            known_reels = dict(db.execute("SELECT shortcode, id FROM reels"))
            changed_posts = db.executemany("""
                INSERT INTO reels (shortcode, url, saved_timestamp) VALUES (?, ?, ?)
                ON CONFLICT (shortcode) DO UPDATE SET
                    url = excluded.url, saved_timestamp = coalesce(excluded.saved_timestamp, reels.saved_timestamp)
                WHERE reels.url <> excluded.url
                   OR (excluded.saved_timestamp IS NOT NULL AND reels.saved_timestamp IS NOT excluded.saved_timestamp)
            """, ((post["shortcode"], post["url"], post["saved_timestamp"]) for post in posts)).rowcount

            source_keys = {}
            occurrences = Counter()
            for collection in collections:
                name = collection["name"]
                identity = (name, collection.get("source_timestamp"))
                occurrences[identity] += 1
                source_key = json.dumps([*identity, occurrences[identity]], ensure_ascii=True)
                db.execute("INSERT OR IGNORE INTO collections (source_key, name, name_key) VALUES (?, ?, ?)",
                           (source_key, name, name.casefold() if name is not None else None))
                source_keys[collection["id"]] = source_key

            collection_ids = dict(db.execute("SELECT source_key, id FROM collections"))
            reel_ids = dict(db.execute("SELECT shortcode, id FROM reels"))
            dirty = {reel_ids[reel] for reel in reel_ids.keys() - known_reels.keys()}
            existing_captions = dict(db.execute("SELECT reel_id, caption FROM reel_captions"))
            captions = [(reel_ids[post["shortcode"]], post["caption"]) for post in posts
                        if post.get("caption") and existing_captions.get(reel_ids[post["shortcode"]]) != post["caption"]]
            db.executemany("""
                INSERT INTO reel_captions (reel_id, caption) VALUES (?, ?)
                ON CONFLICT (reel_id) DO UPDATE SET caption = excluded.caption
            """, captions)
            dirty.update(reel_id for reel_id, _ in captions)
            memberships = {
                (reel_ids[post["shortcode"]], collection_ids[source_keys[collection_id]])
                for post in posts for collection_id in post["collection_ids"]
            }
            memberships.difference_update(
                tuple(row) for row in db.execute("SELECT reel_id, collection_id FROM memberships")
            )
            db.executemany("INSERT INTO memberships VALUES (?, ?)", memberships)
            dirty.update(reel_id for reel_id, _ in memberships)

            if dirty and len(dirty) == len(reel_ids):
                self.reindex(db)
            else:
                for reel_id in sorted(dirty):
                    self.reindex(db, reel_id)
            if changed_posts and not dirty:
                db.execute("UPDATE recall_version SET revision=revision+1")
            if export_revision is not None:
                db.execute("""
                    INSERT INTO export_imports (source_key, revision) VALUES (?, ?)
                    ON CONFLICT (source_key) DO UPDATE SET revision = excluded.revision
                """, export_revision)
        summary = manifest["summary"]
        return {
            "files_scanned": summary["files_scanned"],
            "unique_posts_in_upload": len(posts),
            "new_posts": len(reel_ids) - len(known_reels),
            "library_total": len(reel_ids),
            "collection_rows_in_upload": len(collections),
            "invalid_or_missing_links": summary["invalid_links"],
            "duplicate_links_in_upload": summary["duplicate_links"],
        }

    @staticmethod
    def filters(query, collection, collection_id, saved_after, saved_before):
        conditions = []
        params = []
        if query is not None:
            words = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
            if not words:
                raise CatalogError("Enter a word to search your catalog.")
            conditions.append("r.id IN (SELECT rowid FROM reel_search WHERE reel_search MATCH ?)")
            params.append(" AND ".join(f'"{word}"' for word in words))
        if collection is not None:
            conditions.append("""EXISTS (
                SELECT 1 FROM memberships m JOIN collections c ON c.id = m.collection_id
                WHERE m.reel_id = r.id AND c.name_key = ?
            )""")
            params.append(collection.casefold())
        if collection_id is not None:
            conditions.append("EXISTS (SELECT 1 FROM memberships m WHERE m.reel_id = r.id AND m.collection_id = ?)")
            params.append(collection_id)
        if saved_after is not None:
            conditions.append("r.saved_timestamp >= ?")
            params.append(date_bound(saved_after))
        if saved_before is not None:
            conditions.append("r.saved_timestamp < ?")
            params.append(date_bound(saved_before))
        return conditions, params

    def find(self, *, query=None, collection=None, collection_id=None, saved_after=None, saved_before=None,
             cursor=0, limit=20):
        conditions, params = self.filters(query, collection, collection_id, saved_after, saved_before)
        if not self.path.is_file():
            return {"items": [], "next_cursor": None}

        where = " AND ".join(["r.id > ?", *conditions])
        with self.connect() as db:
            db.execute("BEGIN")
            rows = db.execute(f"SELECT r.* FROM reels r WHERE {where} ORDER BY r.id LIMIT ?",
                              (cursor, *params, limit + 1)).fetchall()
            items = self.records(db, rows[:limit])
        return {"items": items, "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None}

    def browse(self, *, query=None, collection=None, collection_id=None, saved_after=None, saved_before=None,
               offset=0, limit=12, match=None, learning=False, reel_id=None):
        conditions, params = self.filters(query, collection, collection_id, saved_after, saved_before)
        source = "FROM reels r LEFT JOIN reel_captions t ON t.reel_id = r.id"
        ordering = "r.saved_timestamp DESC, r.id DESC"
        order_params = ()
        if reel_id is not None:
            conditions.append("r.shortcode = ?")
            params.append(reel_id)
        if match is not None:
            source += " JOIN reel_search ON reel_search.rowid = r.id"
            conditions.append("reel_search MATCH ?")
            params.append(match)
            ordering = "bm25(reel_search), " + ordering
            if learning:
                cues = " OR ".join("instr(lower(t.caption), ?) > 0" for _ in LEARNING_CUES)
                ordering = f"CASE WHEN {cues} THEN 0 ELSE 1 END, " + ordering
                order_params = LEARNING_CUES
        where = " AND ".join(conditions) or "1"
        with self.connect() as db:
            db.execute("BEGIN")
            total, captioned = db.execute(
                f"SELECT count(*), count(t.caption) {source} WHERE {where}", params,
            ).fetchone()
            rows = db.execute(f"""
                SELECT r.*, t.caption {source} WHERE {where}
                ORDER BY {ordering} LIMIT ? OFFSET ?
            """, (*params, *order_params, limit, offset)).fetchall()
            items = self.records(db, rows)
        for item, row in zip(items, rows):
            item["caption"] = row["caption"]
        return {"items": items, "total": total, "captioned": captioned,
                "next_offset": offset + limit if offset + limit < total else None}

    def dashboard_overview(self):
        with self.connect() as db:
            db.execute("BEGIN")
            posts = db.execute("SELECT count(*) FROM reels").fetchone()[0]
            captions = db.execute("SELECT count(*) FROM reel_captions").fetchone()[0]
            collections = db.execute("""
                SELECT count(*), count(*) FILTER (WHERE source_key GLOB ?) FROM collections
            """, (PERSONAL_PREFIX + "*",)).fetchone()
            top = db.execute("""
                SELECT c.id, c.name, c.source_key, count(m.reel_id) AS reel_count
                FROM collections c LEFT JOIN memberships m ON m.collection_id = c.id
                GROUP BY c.id ORDER BY reel_count DESC, c.id LIMIT 6
            """).fetchall()
        return {"posts": posts, "captions": captions, "collections": collections[0], "personal": collections[1],
                "top_collections": [self.collection_record(row) for row in top]}

    def get(self, reel_id):
        if not self.path.is_file():
            return None
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM reels WHERE shortcode = ?", (reel_id,)).fetchone()
            return self.records(db, [row])[0] if row is not None else None

    def list_collections(self, cursor=0, limit=20, origin=None):
        if not self.path.is_file():
            return {"items": [], "next_cursor": None}
        condition, params = "", ()
        if origin is not None:
            condition = "AND c.source_key GLOB ?" if origin == "personal" else "AND c.source_key NOT GLOB ?"
            params = (PERSONAL_PREFIX + "*",)
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT c.id, c.name, c.source_key, count(m.reel_id) AS reel_count
                FROM collections c LEFT JOIN memberships m ON m.collection_id = c.id
                WHERE c.id > ? {condition} GROUP BY c.id ORDER BY c.id LIMIT ?
            """, (cursor, *params, limit + 1)).fetchall()
        items = [self.collection_record(row) for row in rows[:limit]]
        return {"items": items, "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None}

    def create_collection(self, name):
        name = name.strip()
        if not name:
            raise CatalogError("Enter a collection name.")
        name_key = name.casefold()
        source_key = PERSONAL_PREFIX + name_key
        with self.connect(create=True) as db, db:
            inserted = db.execute("""
                INSERT INTO collections (source_key, name, name_key) VALUES (?, ?, ?)
                ON CONFLICT (source_key) DO NOTHING
            """, (source_key, name, name_key)).rowcount
            row = db.execute("""
                SELECT c.id, c.name, c.source_key, count(m.reel_id) AS reel_count
                FROM collections c LEFT JOIN memberships m ON m.collection_id = c.id
                WHERE c.source_key = ? GROUP BY c.id
            """, (source_key,)).fetchone()
        return {"collection": self.collection_record(row), "created": bool(inserted)}

    def change_membership(self, collection_id, reel_id, *, add):
        if not self.path.is_file():
            raise CatalogError("Create a personal collection and import the post first.")
        with self.connect(create=True) as db, db:
            db.execute("BEGIN IMMEDIATE")
            collection = db.execute("SELECT source_key FROM collections WHERE id = ?", (collection_id,)).fetchone()
            if collection is None:
                raise CatalogError("That collection was not found in your library.")
            if not collection["source_key"].startswith(PERSONAL_PREFIX):
                raise CatalogError("Choose a personal ReelMind collection for membership changes.")
            reel = db.execute("SELECT id FROM reels WHERE shortcode = ?", (reel_id,)).fetchone()
            if reel is None:
                raise CatalogError("Import the selected post into your library first.")

            if add:
                sql = "INSERT OR IGNORE INTO memberships (reel_id, collection_id) VALUES (?, ?)"
            else:
                sql = "DELETE FROM memberships WHERE reel_id = ? AND collection_id = ?"
            changed = db.execute(sql, (reel["id"], collection_id)).rowcount > 0
            if changed:
                self.reindex(db, reel["id"])
        return {"collection_id": collection_id, "reel_id": reel_id, "in_collection": add, "changed": changed}

    @staticmethod
    def collection_record(row):
        return {
            "collection_id": row["id"], "name": row["name"],
            "origin": "personal" if row["source_key"].startswith(PERSONAL_PREFIX) else "imported",
            "reel_count": row["reel_count"],
        }

    @staticmethod
    def reindex(db, reel_id=None):
        db.execute("UPDATE recall_version SET revision=revision+1")
        db.execute("UPDATE recall_index_state SET concepts=NULL, model=NULL")
        if reel_id is None:
            db.execute("DELETE FROM recall_vectors")
            db.execute("DELETE FROM recall_concepts")
            db.execute("DELETE FROM reel_search")
            condition, params = "", ()
        else:
            db.execute("DELETE FROM recall_vectors WHERE reel_id = ?", (reel_id,))
            db.execute("DELETE FROM recall_concepts WHERE reel_id = ?", (reel_id,))
            db.execute("DELETE FROM reel_search WHERE rowid = ?", (reel_id,))
            condition, params = "WHERE r.id = ?", (reel_id,)
        db.execute(f"""
            INSERT INTO reel_search (rowid, terms)
            SELECT r.id, r.shortcode || ' ' || coalesce(t.caption, '') || ' '
                || coalesce(k.transcript_text, '') || ' ' || coalesce(k.ocr_text, '') || ' '
                || coalesce(group_concat(c.name, ' '), '')
            FROM reels r
            LEFT JOIN reel_captions t ON t.reel_id = r.id
            LEFT JOIN reel_knowledge k ON k.reel_id = r.id
            LEFT JOIN memberships m ON m.reel_id = r.id
            LEFT JOIN collections c ON c.id = m.collection_id
            {condition} GROUP BY r.id
        """, params)

    @staticmethod
    def records(db, rows):
        if not rows:
            return []
        names = {row["id"]: [] for row in rows}
        counts = Counter()
        marks = ", ".join("?" for _ in rows)
        for link in db.execute(f"""
            SELECT m.reel_id, c.name FROM memberships m JOIN collections c ON c.id = m.collection_id
            WHERE m.reel_id IN ({marks}) ORDER BY m.collection_id
        """, tuple(names)):
            reel_id = link["reel_id"]
            counts[reel_id] += 1
            if len(names[reel_id]) < 20 and link["name"] is not None:
                names[reel_id].append(link["name"])
        return [{
            "reel_id": row["shortcode"], "url": row["url"], "saved_timestamp": row["saved_timestamp"],
            "collections": names[row["id"]], "collection_count": counts[row["id"]],
        } for row in rows]

    def save_knowledge(self, shortcode, *, status, transcript_text="", ocr_text="", segments=(),
                       frame_count=0, duration_s=None, drive_id=None, error=None):
        """Persist extracted video knowledge for a reel and refresh its FTS5 index."""
        updated_at = int(datetime.now(timezone.utc).timestamp())
        with self.connect(create=True) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM reels WHERE shortcode = ?", (shortcode,)).fetchone()
            if row is None:
                raise CatalogError(f"Reel '{shortcode}' is not in the catalog.")
            reel_id = row["id"]
            db.execute("""
                INSERT INTO reel_knowledge (
                    reel_id, status, transcript_text, ocr_text, frame_count, duration_s, drive_id, error, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (reel_id) DO UPDATE SET
                    status = excluded.status,
                    transcript_text = excluded.transcript_text,
                    ocr_text = excluded.ocr_text,
                    frame_count = excluded.frame_count,
                    duration_s = excluded.duration_s,
                    drive_id = coalesce(excluded.drive_id, reel_knowledge.drive_id),
                    error = excluded.error,
                    updated_at = excluded.updated_at
            """, (reel_id, status, transcript_text, ocr_text, frame_count, duration_s, drive_id, error, updated_at))
            if segments or status in {"completed", "partial"}:
                db.execute("DELETE FROM reel_segments WHERE reel_id = ?", (reel_id,))
                if segments:
                    db.executemany(
                        "INSERT INTO reel_segments (reel_id, start_s, end_s, text) VALUES (?, ?, ?, ?)",
                        [(reel_id, float(s["start_s"]), float(s["end_s"]), s["text"]) for s in segments],
                    )
            self.reindex(db, reel_id)

    def add_text_evidence(self, rows):
        """Insert validated transfer rows atomically. Never replace existing evidence."""
        imported = 0
        with self.connect(create=True) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for item in rows:
                reel = db.execute("SELECT id FROM reels WHERE shortcode=?", (item["reel_id"],)).fetchone()
                if not reel:
                    raise CatalogError("Import the corresponding Instagram saves first.")
                rid = reel[0]
                result = db.execute("""
                    INSERT INTO reel_knowledge(reel_id,status,transcript_text,ocr_text,updated_at)
                    VALUES(?, 'completed', ?, ?, unixepoch()) ON CONFLICT(reel_id) DO NOTHING
                """, (rid, item["transcript_text"], item["ocr_text"]))
                if not result.rowcount:
                    continue
                db.executemany("INSERT INTO reel_segments(reel_id,start_s,end_s,text) VALUES(?,?,?,?)",
                               ((rid, s["start_s"], s["end_s"], s["text"]) for s in item["segments"]))
                self.reindex(db, rid)
                imported += 1
        return {"added": imported, "skipped": len(rows)-imported}

    def get_knowledge(self, shortcodes):
        """Return metadata, caption, extracted transcript, OCR text, and timestamped segments."""
        if not self.path.is_file() or not shortcodes:
            return []
        codes = list(dict.fromkeys(shortcodes))[:20]
        marks = ", ".join("?" for _ in codes)
        with self.connect(create=True) as db:
            db.execute("BEGIN")
            rows = db.execute(f"""
                SELECT r.*, t.caption, k.status, k.transcript_text, k.ocr_text,
                       k.frame_count, k.duration_s, k.drive_id, k.error, k.updated_at
                FROM reels r
                LEFT JOIN reel_captions t ON t.reel_id = r.id
                LEFT JOIN reel_knowledge k ON k.reel_id = r.id
                WHERE r.shortcode IN ({marks})
            """, codes).fetchall()
            records = {item["reel_id"]: item for item in self.records(db, rows)}
            by_id = {row["id"]: row for row in rows}
            seg_map = {rid: [] for rid in by_id}
            if by_id:
                id_marks = ", ".join("?" for _ in by_id)
                for seg in db.execute(f"""
                    SELECT reel_id, start_s, end_s, text FROM reel_segments
                    WHERE reel_id IN ({id_marks}) ORDER BY start_s, id
                """, tuple(by_id)):
                    seg_map[seg["reel_id"]].append({
                        "start_s": seg["start_s"], "end_s": seg["end_s"], "text": seg["text"],
                    })
        results = []
        for row in rows:
            item = records[row["shortcode"]]
            item["caption"] = row["caption"]
            item["knowledge"] = {
                "status": row["status"] or "pending",
                "transcript_text": row["transcript_text"] or "",
                "ocr_text": row["ocr_text"] or "",
                "frame_count": row["frame_count"] or 0,
                "duration_s": row["duration_s"],
                "drive_id": row["drive_id"],
                "error": row["error"],
                "updated_at": row["updated_at"],
                "segments": seg_map[row["id"]],
            }
            results.append(item)
        return results

    def list_pending_reels(self, *, collection=None, saved_after=None, saved_before=None,
                           limit=10, include_failed=False):
        """List reels needing video knowledge extraction, newest first."""
        if not self.path.is_file():
            return []
        conditions, params = self.filters(None, collection, None, saved_after, saved_before)
        if include_failed:
            conditions.append("(k.status IS NULL OR k.status <> 'completed')")
        else:
            conditions.append("(k.reel_id IS NULL OR k.status = 'partial')")
        where = " AND ".join(conditions)
        with self.connect(create=True) as db:
            db.execute("BEGIN")
            rows = db.execute(f"""
                SELECT r.* FROM reels r
                LEFT JOIN reel_knowledge k ON k.reel_id = r.id
                WHERE {where}
                ORDER BY r.saved_timestamp DESC, r.id DESC
                LIMIT ?
            """, (*params, limit)).fetchall()
            return self.records(db, rows)
