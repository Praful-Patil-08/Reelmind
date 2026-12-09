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
CREATE INDEX IF NOT EXISTS collection_names ON collections (name_key);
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

    def keep_idea(self, body, *, title=None, sources=()):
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
            db.executemany("""
                INSERT INTO reels (shortcode, url, saved_timestamp) VALUES (?, ?, ?)
                ON CONFLICT (shortcode) DO UPDATE SET
                    url = excluded.url, saved_timestamp = coalesce(excluded.saved_timestamp, reels.saved_timestamp)
                WHERE reels.url <> excluded.url
                   OR (excluded.saved_timestamp IS NOT NULL AND reels.saved_timestamp IS NOT excluded.saved_timestamp)
            """, ((post["shortcode"], post["url"], post["saved_timestamp"]) for post in posts))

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
        if reel_id is None:
            db.execute("DELETE FROM reel_search")
            condition, params = "", ()
        else:
            db.execute("DELETE FROM reel_search WHERE rowid = ?", (reel_id,))
            condition, params = "WHERE r.id = ?", (reel_id,)
        db.execute(f"""
            INSERT INTO reel_search (rowid, terms)
            SELECT r.id, r.shortcode || ' ' || coalesce(t.caption, '') || ' ' || coalesce(group_concat(c.name, ' '), '')
            FROM reels r
            LEFT JOIN reel_captions t ON t.reel_id = r.id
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
