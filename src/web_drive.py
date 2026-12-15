"""Read only the Instagram exports a hosted account selected in Google Drive."""

from base64 import urlsafe_b64encode
from collections import OrderedDict
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from time import time
from urllib.parse import urlencode
import json
import os
import re
import sqlite3

from cryptography.fernet import Fernet, InvalidToken
import httpx

from src.catalog import CatalogError
from src.parser import ExportError, scan_exports
from src.plugin_upload import MAX_FILE_BYTES


SCOPE = "https://www.googleapis.com/auth/drive.file"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_DRIVE = "https://www.googleapis.com/drive/v3/files/"
SYNC_SECONDS = 300
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,160}")
FRIENDLY_SYNC_ERROR = "Drive sync could not read your export. Check the selected files or reconnect Google Drive."


class DriveSync:
    def __init__(self, root, origin, credentials, *, transport=None):
        self.client_id, self.client_secret, self.picker_key, self.app_id, encryption_key = credentials
        if not self.app_id.isascii() or not self.app_id.isdecimal():
            raise ValueError("Set REELMIND_GOOGLE_PROJECT_NUMBER to the Google Cloud project number.")
        self.cipher = Fernet(encryption_key)
        self.callback = origin + "/account/drive/callback"
        self.transport = transport
        self.db_path = root / "drive.sqlite3"
        self.db_path.touch(mode=0o600, exist_ok=True)
        self.states = OrderedDict()
        self.state_lock = Lock()
        self.account_locks = [Lock() for _ in range(32)]
        with self.database() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS drive_connections(
                    account TEXT PRIMARY KEY,
                    refresh_token BLOB NOT NULL,
                    sources TEXT NOT NULL DEFAULT '{}',
                    checked_at REAL NOT NULL DEFAULT 0,
                    problem TEXT NOT NULL DEFAULT ''
                )
            """)

    @classmethod
    def from_env(cls, root, origin):
        var_names = ("REELMIND_GOOGLE_CLIENT_ID", "REELMIND_GOOGLE_CLIENT_SECRET",
                     "REELMIND_GOOGLE_PICKER_KEY", "REELMIND_GOOGLE_PROJECT_NUMBER", "REELMIND_DRIVE_TOKEN_KEY")
        values = tuple(os.environ.get(name, "") for name in var_names)
        if not any(values):
            return None
        if not all(values):
            raise ValueError("Configure all five Google Drive settings, or leave them all unset.")
        return cls(root, origin, values)

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def account_lock(self, account):
        return self.account_locks[hash(account) % len(self.account_locks)]

    def client(self):
        return httpx.Client(timeout=15, trust_env=False, transport=self.transport)

    def begin(self, account, session):
        state = token_urlsafe(32)
        verifier = token_urlsafe(48)
        challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
        with self.state_lock:
            self.states[state] = (account, session, verifier, time() + 600)
            if len(self.states) > 1024:
                self.states.popitem(last=False)
        return GOOGLE_AUTH + "?" + urlencode({
            "client_id": self.client_id, "redirect_uri": self.callback, "response_type": "code",
            "scope": SCOPE, "access_type": "offline", "prompt": "consent", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })

    def finish(self, account, session, state, code):
        with self.state_lock:
            pending = self.states.get(state)
            if not pending or pending[:2] != (account, session) or pending[3] < time() or not code:
                raise CatalogError("Google Drive authorization expired. Start again from Account.")
            self.states.pop(state)
        with self.account_lock(account), self.client() as client:
            tokens = self.exchange(client, grant_type="authorization_code", code=code,
                                   code_verifier=pending[2], redirect_uri=self.callback)
            refresh = tokens.get("refresh_token")
            if not refresh or SCOPE not in tokens.get("scope", "").split():
                raise CatalogError("Google Drive did not grant ongoing access to selected files.")
            with self.database() as db:
                db.execute("INSERT OR REPLACE INTO drive_connections(account, refresh_token) VALUES (?, ?)",
                           (account, self.cipher.encrypt(refresh.encode())))

    def exchange(self, client, **arguments):
        response = client.post(GOOGLE_TOKEN, data={
            "client_id": self.client_id, "client_secret": self.client_secret, **arguments,
        })
        if not response.is_success:
            raise CatalogError("Google Drive authorization failed. Reconnect from Account.")
        return response.json()

    def connection(self, account):
        with self.database() as db:
            return db.execute("SELECT * FROM drive_connections WHERE account = ?", (account,)).fetchone()

    def status(self, account):
        row = self.connection(account)
        return {"connected": row is not None, "files": len(json.loads(row["sources"])) if row else 0,
                "problem": row["problem"] if row else ""}

    def access_token(self, client, row):
        if row is None:
            raise CatalogError("Connect Google Drive first.")
        try:
            refresh = self.cipher.decrypt(row["refresh_token"]).decode()
        except InvalidToken:
            raise CatalogError("The Drive connection could not be read. Reconnect from Account.") from None
        data = self.exchange(client, grant_type="refresh_token", refresh_token=refresh)
        return data["access_token"]

    def picker(self, account):
        with self.account_lock(account), self.client() as client:
            token = self.access_token(client, self.connection(account))
        return {"app_id": self.app_id, "developer_key": self.picker_key, "access_token": token}

    def disconnect(self, account):
        with self.account_lock(account), self.database() as db:
            db.execute("DELETE FROM drive_connections WHERE account = ?", (account,))

    @staticmethod
    def file_version(client, token, file_id):
        response = client.get(GOOGLE_DRIVE + file_id, params={
            "fields": "name,version,size,trashed,capabilities(canDownload)", "supportsAllDrives": "true",
        }, headers={"Authorization": "Bearer " + token})
        if not response.is_success:
            raise CatalogError("A selected Drive export is unavailable. Check access or select it again.")
        data = response.json()
        if (data.get("trashed") or not data.get("capabilities", {}).get("canDownload")
                or not data.get("name", "").lower().endswith(".json")
                or not 0 < int(data.get("size", "0")) <= MAX_FILE_BYTES or not data.get("version")):
            raise CatalogError("Choose downloadable Instagram Saved JSON files up to 25 MiB.")
        return data["version"]

    @staticmethod
    def download(client, token, file_id, destination):
        headers = {"Authorization": "Bearer " + token, "Accept-Encoding": "identity"}
        with client.stream("GET", GOOGLE_DRIVE + file_id, params={"alt": "media", "supportsAllDrives": "true"},
                           headers=headers) as response:
            if (response.status_code != 200
                    or response.headers.get("content-encoding", "identity").lower() != "identity"):
                raise CatalogError("Google Drive could not send the selected export.")
            size = 0
            with destination.open("xb") as output:
                for chunk in response.iter_bytes(64 * 1024):
                    size += len(chunk)
                    if size > MAX_FILE_BYTES:
                        raise CatalogError("Choose a JSON file up to 25 MiB.")
                    output.write(chunk)

    def select(self, account, files, catalog):
        if not isinstance(files, list) or not 1 <= len(files) <= 2 or any(
            not isinstance(file_id, str) or not FILE_ID.fullmatch(file_id) for file_id in files
        ):
            raise CatalogError("Choose one or two Instagram Saved JSON files.")
        with self.account_lock(account), self.client() as client:
            row = self.connection(account)
            token = self.access_token(client, row)
            previous = json.loads(row["sources"])
            sources = {file_id: previous.get(file_id) for file_id in files}
            return self.import_changed(client, token, account, catalog, sources)

    def sync(self, account, catalog):
        with self.account_lock(account):
            row = self.connection(account)
            if row is None:
                raise CatalogError("Connect Google Drive first.")
            sources = json.loads(row["sources"])
            if not sources:
                raise CatalogError("Choose Google Drive exports first.")
            try:
                with self.client() as client:
                    token = self.access_token(client, row)
                    return self.import_changed(client, token, account, catalog, sources)
            except (CatalogError, ExportError, httpx.HTTPError, OSError, ValueError, RecursionError, KeyError):
                with self.database() as db:
                    db.execute("UPDATE drive_connections SET checked_at=?, problem=? WHERE account=?",
                               (time(), FRIENDLY_SYNC_ERROR, account))
                raise CatalogError(FRIENDLY_SYNC_ERROR) from None

    def import_changed(self, client, token, account, catalog, sources):
        versions = {file_id: self.file_version(client, token, file_id) for file_id in sources}
        with TemporaryDirectory(prefix="reelmind-drive-") as directory:
            paths = []
            for index, (file_id, version) in enumerate(versions.items()):
                if version != sources[file_id]:
                    path = Path(directory) / f"{index}.json"
                    self.download(client, token, file_id, path)
                    paths.append(path)
            result = {"new_posts": 0}
            if paths:
                result = catalog.import_manifest(scan_exports(paths, include_captions=True))
        with self.database() as db:
            db.execute("UPDATE drive_connections SET sources=?, checked_at=?, problem='' WHERE account=?",
                       (json.dumps(versions), time(), account))
        return result

    def run_background(self, catalog_for):
        stop = Event()

        def run():
            while not stop.is_set():
                with self.database() as db:
                    accounts = db.execute(
                        "SELECT account FROM drive_connections WHERE sources != '{}' AND checked_at <= ? ORDER BY checked_at LIMIT 8",
                        (time() - SYNC_SECONDS,),
                    ).fetchall()
                for row in accounts:
                    if stop.is_set():
                        return
                    try:
                        self.sync(row["account"], catalog_for(row["account"]))
                    except (CatalogError, sqlite3.Error):
                        continue
                stop.wait(30)

        worker = Thread(target=run, name="reelmind-drive", daemon=True)
        worker.start()
        return stop, worker
