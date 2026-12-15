"""Durable single-host queue. The OS releases the worker lock on process exit."""

import os
import random
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import time
from contextlib import contextmanager

from src.catalog import CatalogError


SCHEMA = """
CREATE TABLE IF NOT EXISTS analysis_jobs (
    reel_id TEXT PRIMARY KEY REFERENCES reels(shortcode) ON DELETE CASCADE,
    state TEXT NOT NULL, message TEXT NOT NULL, priority INTEGER NOT NULL,
    started REAL NOT NULL, finished REAL, attempts INTEGER NOT NULL DEFAULT 0
)
"""


@contextmanager
def worker_lock(path):
    # A separate SQLite lock file keeps the catalog writable during extraction.
    from contextlib import closing

    with closing(sqlite3.connect(path)) as lock:
        while True:
            try:
                lock.execute("BEGIN EXCLUSIVE")
                break
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
        yield


def worker_count():
    available = 2 if (os.cpu_count() or 1) >= 4 else 1
    try:
        return min(available, max(1, int(os.getenv("REELMIND_WORKERS", "2"))))
    except ValueError:
        return 1


def snapshot(row):
    finished = row["finished"]
    failed = row["state"] == "failed"
    status = "running" if finished is None else ("failed" if failed else "completed")
    if row["state"] == "paused":
        status = "paused"
    return {"reel_id": row["reel_id"], "stage": row["state"], "message": row["message"],
            "attempts": row["attempts"], "error": row["message"] if failed else None,
            "elapsed_s": round(max(0, (finished or time.time()) - row["started"]), 1),
            "status": status}


class Jobs:
    def __init__(self, catalog, pool, extract):
        self.catalog = catalog
        self.pool = pool
        self.extract = extract
        with catalog.connect() as db:
            db.execute(SCHEMA)
            if db.execute("SELECT 1 FROM analysis_jobs WHERE finished IS NULL AND state!='paused'").fetchone():
                self.pool.submit(self.drain)

    def status(self, rid):
        with self.catalog.connect() as db:
            row = db.execute("SELECT * FROM analysis_jobs WHERE reel_id=?", (rid,)).fetchone()
            return snapshot(row) if row else None

    def enqueue(self, rid, priority=1):
        self.enqueue_many([rid], priority)
        return self.status(rid)

    def enqueue_many(self, ids, priority=0):
        with self.catalog.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = {row[0] for row in db.execute("SELECT reel_id FROM analysis_jobs WHERE finished IS NULL")}
            new = [rid for rid in dict.fromkeys(ids) if rid not in pending]
            if len(pending) + len(new) > 256:
                raise CatalogError("Please let some reels finish before adding more.")
            db.executemany("""INSERT OR REPLACE INTO analysis_jobs(reel_id,state,message,priority,started)
                              VALUES(?, 'queued','Queued for analysis…',?,?)""",
                           ((rid, priority, time.time()) for rid in new))
        if new:
            self.pool.submit(self.drain)

    def control(self, ids, action):
        changes = {
            "pause": ("state='paused', message='Paused'", "queued"),
            "resume": ("state='queued', message='Waiting…'", "paused"),
            "prioritize": ("priority=2", "queued"),
        }
        if action not in changes:
            raise CatalogError("Unknown analysis action.")
        update, state = changes[action]
        with self.catalog.connect() as db, db:
            result = db.executemany(
                f"UPDATE analysis_jobs SET {update} WHERE reel_id=? AND state=? AND finished IS NULL",
                ((rid, state) for rid in ids),
            )
        if action == "resume" and result.rowcount:
            self.pool.submit(self.drain)

    def stage(self, rid, state, message, *, done=False):
        with self.catalog.connect() as db, db:
            db.execute("UPDATE analysis_jobs SET state=?, message=?, finished=? WHERE reel_id=?",
                       (state, message, time.time() if done else None, rid))

    def drain(self):
        with worker_lock(self.catalog.path.with_suffix(".worker")):
            # The process lock guarantees any unfinished claims belong to a stopped worker.
            with self.catalog.connect() as db, db:
                db.execute("UPDATE analysis_jobs SET state='queued' WHERE finished IS NULL AND state!='paused'")
            workers = worker_count()
            with ThreadPoolExecutor(max_workers=workers) as pool:
                tasks = [pool.submit(self.consume) for _ in range(workers)]
                for task in tasks:
                    task.result()

    def consume(self):
        while True:
            with self.catalog.connect() as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("""SELECT * FROM analysis_jobs WHERE finished IS NULL AND state='queued'
                                    ORDER BY priority DESC, started LIMIT 1""").fetchone()
                if not row:
                    return
                rid = row["reel_id"]
                db.execute("UPDATE analysis_jobs SET state='starting', attempts=attempts+1 WHERE reel_id=?", (rid,))
            if row["attempts"] >= 3:
                self.stage(rid, "failed", "Analysis interrupted repeatedly. Retry manually.", done=True)
                continue
            try:
                self.extract(rid, lambda state, message: self.stage(rid, state, message))
            except Exception as exc:
                # Do not expose downloader output, cookies or paths in status responses.
                transient = isinstance(exc, (TimeoutError, ConnectionError, sqlite3.OperationalError))
                if transient and row["attempts"] < 2:
                    self.stage(rid, "retrying", "Temporary failure. Retrying…")
                    time.sleep(2 ** row["attempts"] + random.random())
                    self.stage(rid, "queued", "Waiting to retry…")
                    continue
                message = "Could not finish reading this reel. Try again later."
                err_text = str(exc)
                for safe_prefix in (
                    "Instagram requires sign-in",
                    "Instagram reported rate limiting",
                    "Could not reach Instagram",
                    "This post is no longer available on Instagram",
                    "Instagram did not expose a downloadable video",
                    "Instagram did not return a downloadable video",
                    "The downloaded file is not a readable video",
                    "The reel exceeded the server download limit",
                    "ffmpeg is required",
                    "The media operation timed out",
                ):
                    if safe_prefix in err_text:
                        message = f"{safe_prefix}."
                        break
                self.stage(rid, "failed", message, done=True)
            else:
                self.stage(rid, "ready", "Analysis is ready.", done=True)
