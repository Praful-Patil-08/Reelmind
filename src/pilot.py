"""Archive one explicit export entry, or fetch an archived clip for audio extraction."""

import fcntl
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from src.media import MediaError, download_mp4, extract_audio, fingerprint, validate_mp4
from src.parser import normalize_url


class PilotError(RuntimeError):
    pass


def validate_shortcode(shortcode):
    if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", shortcode) is None:
        raise PilotError("Provide the shortcode from the selected Instagram URL.")


def find_reel(manifest, shortcode):
    try:
        with manifest.open(encoding="utf-8") as source:
            posts = json.load(source)["posts"]
        for post in posts:
            if post["shortcode"] == shortcode:
                link = normalize_url(post["url"])
                if link is not None and link[0] == shortcode:
                    return link[1]
                break
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise PilotError("Run scan to build a readable export manifest first.") from exc
    raise PilotError("The selected shortcode could not be found as a valid link in the manifest.")


def private_directory(path):
    if path.resolve() != path:
        raise PilotError("ReelMind's private working directories must be inside the project.")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


@contextmanager
def open_catalog(work):
    lock = work / "pilot.lock"
    database = work / "archive.sqlite3"
    if lock.is_symlink() or database.is_symlink():
        raise PilotError("The pilot lock and catalog must be ordinary local files.")
    with lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise PilotError("Another pilot command is already running.") from exc
        database.touch(mode=0o600, exist_ok=True)
        with closing(sqlite3.connect(database)) as db:
            db.row_factory = sqlite3.Row
            db.execute("""
                CREATE TABLE IF NOT EXISTS archive (
                    shortcode TEXT PRIMARY KEY,
                    drive_id TEXT NOT NULL UNIQUE,
                    size INTEGER NOT NULL,
                    checksum TEXT NOT NULL,
                    archived INTEGER NOT NULL DEFAULT 0
                )
            """)
            yield db


def confirm_upload(metadata, file_id, size, checksum):
    if (metadata.get("id") != file_id or metadata.get("trashed")
            or metadata.get("mimeType") != "video/mp4" or metadata.get("size") != str(size)
            or metadata.get("md5Checksum") != checksum):
        raise PilotError("Drive's file metadata did not match the verified MP4. The archive was not confirmed.")


def archive_one(db, drive, shortcode, url, work, cookies=None):
    staged = work / f"{shortcode}.mp4"
    row = db.execute("SELECT * FROM archive WHERE shortcode = ?", (shortcode,)).fetchone()
    if row is not None:
        metadata = drive.metadata(row["drive_id"])
        if metadata is not None:
            confirm_upload(metadata, row["drive_id"], row["size"], row["checksum"])
            with db:
                db.execute("UPDATE archive SET archived = 1 WHERE shortcode = ?", (shortcode,))
            staged.unlink(missing_ok=True)
            return "Verified MP4 already archived in Google Drive."
        if row["archived"]:
            raise PilotError("The archived file is missing or inaccessible in Google Drive.")

    if staged.exists():
        try:
            validate_mp4(staged, decode=True)
        except MediaError:
            download_mp4(url, staged, cookies)
    else:
        download_mp4(url, staged, cookies)
    size, checksum = fingerprint(staged)
    file_id = row["drive_id"] if row is not None else drive.reserve_id()
    with db:
        db.execute("""
            INSERT INTO archive (shortcode, drive_id, size, checksum) VALUES (?, ?, ?, ?)
            ON CONFLICT(shortcode) DO UPDATE SET size = excluded.size, checksum = excluded.checksum
        """, (shortcode, file_id, size, checksum))

    metadata = drive.upload(file_id, shortcode, staged)
    confirm_upload(metadata, file_id, size, checksum)
    with db:
        db.execute("UPDATE archive SET archived = 1 WHERE shortcode = ?", (shortcode,))
    staged.unlink(missing_ok=True)
    return "Verified MP4 archived in Google Drive."


def extract_archived_audio(db, drive, shortcode, work):
    row = db.execute("SELECT * FROM archive WHERE shortcode = ? AND archived = 1", (shortcode,)).fetchone()
    if row is None:
        raise PilotError("Archive the selected reel with download before extracting audio.")
    output = private_directory(work / "audio")
    with TemporaryDirectory(dir=work) as directory:
        clip = Path(directory) / "reel.mp4"
        audio = Path(directory) / "audio.m4a"
        drive.download(row["drive_id"], clip)
        if fingerprint(clip) != (row["size"], row["checksum"]):
            raise PilotError("The downloaded file did not match the archived MP4 checksum.")
        validate_mp4(clip)
        extract_audio(clip, audio)
        audio.chmod(0o600)
        audio.replace(output / f"{shortcode}.m4a")
    return "Audio saved under data/processed/pilot/audio/."
