"""Authenticated HTTP entry point for the standalone ReelMind dashboard."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit
from uuid import UUID
import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager

import httpx

from src.catalog import Catalog, CatalogError
from src.dashboard import ASSETS, Dashboard, make_handler
from src.extractor import WhisperTranscriber, probe_video
from src.media import MediaError
from src.parser import scan_exports
from src.plugin_upload import MAX_FILE_BYTES
from src.web_drive import DriveSync


COOKIE = "__Host-reelmind"
SESSION_SECONDS = 3600
MAX_CLIP_BYTES = 50 * 1024 * 1024
MAX_ACCOUNT_CLIPS = 12
ORIGIN = re.compile(r"https://[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+")


class HostedServer(ThreadingHTTPServer):
    """Cap concurrent HTTP connections independently of the media worker."""

    def __init__(self, *args, **kwargs):
        self.connections = BoundedSemaphore(32)
        super().__init__(*args, **kwargs)

    def process_request(self, request, address):
        if not self.connections.acquire(blocking=False):
            try:
                request.settimeout(1)
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n"
                                b"Retry-After: 5\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.connections.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.connections.release()


class SupabaseAuth:
    def __init__(self, origin, key, redirect, *, transport=None):
        if not ORIGIN.fullmatch(origin) or not re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", key):
            raise ValueError("Configure a Supabase HTTPS origin and publishable key.")
        self.issuer = origin + "/auth/v1"
        self.key = key
        self.redirect = redirect
        self.transport = transport

    def authenticate(self, *, email, password, signup):
        endpoint = "/signup" if signup else "/token?grant_type=password"
        params = {"redirect_to": self.redirect} if signup else None
        with httpx.Client(timeout=10, trust_env=False, transport=self.transport) as client:
            response = client.post(self.issuer + endpoint, params=params, headers={"apikey": self.key},
                                   json={"email": email, "password": password})
        if response.status_code == 429:
            raise CatalogError("Too many attempts. Wait a minute and try again.")
        if response.status_code >= 500:
            raise CatalogError("Sign-in is temporarily unavailable. Try again shortly.")
        if not response.is_success:
            raise CatalogError("Could not create that account." if signup else
                               "Check your email and password, and confirm your email before signing in.")
        data = response.json()
        if signup and not data.get("access_token"):
            return None
        user = data.get("user") or {}
        if not data.get("access_token") or not user.get("email_confirmed_at"):
            raise CatalogError("Confirm your email address before signing in.")
        return str(UUID(user.get("id", ""))), min(int(data.get("expires_in", SESSION_SECONDS)), SESSION_SECONDS)


class HostedWeb:
    def __init__(self, root, origin, auth, *, drive=None, fetch_public_reels=False, public_signup=False):
        if not ORIGIN.fullmatch(origin):
            raise ValueError("REELMIND_WEB_URL must be the public HTTPS origin.")
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.origin = origin
        self.host = urlsplit(origin).netloc
        self.auth = auth
        self.drive = drive
        self.fetch_public_reels = fetch_public_reels
        self.public_signup = public_signup
        self.sessions = OrderedDict()
        self.dashboards = OrderedDict()
        self.lock = Lock()
        self.upload_slots = BoundedSemaphore(2)
        self.signin_attempts = OrderedDict()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hosted-analysis")
        self.transcriber = WhisperTranscriber(os.environ.get("REELMIND_WHISPER_MODEL", "base"))
        self.account_template = (ASSETS / "account.html").read_text(encoding="utf-8")

    def accepts(self, host, origin, post):
        return host == self.host and (origin == self.origin if post else origin in (None, self.origin))

    @staticmethod
    def session_token(handler):
        cookie = SimpleCookie()
        try:
            cookie.load(handler.headers.get("Cookie", ""))
        except CookieError:
            return ""
        return cookie[COOKIE].value if COOKIE in cookie else ""

    def account(self, token):
        with self.lock:
            session = self.sessions.get(token)
            if session is None:
                return None
            account, expires = session
            if expires <= monotonic():
                self.sessions.pop(token, None)
                return None
            self.sessions.move_to_end(token)
            return account

    def account_key(self, account):
        return self.catalog_for(account).path.stem

    def catalog_for(self, account):
        return Catalog(self.root / "catalogs", self.auth.issuer, account)

    def dashboard_for(self, account):
        with self.lock:
            dashboard = self.dashboards.get(account)
            if dashboard is None:
                catalog = self.catalog_for(account)
                folder = self.root / "accounts" / catalog.path.stem
                dashboard = Dashboard(catalog, folder / "unused-exports", evidence_dir=folder / "evidence",
                                      uploaded_media_dir=folder / "clips", analysis_pool=self.pool,
                                      transcriber=self.transcriber, fetch_public_reels=self.fetch_public_reels)
                self.dashboards[account] = dashboard
                if len(self.dashboards) > 128:
                    self.dashboards.popitem(last=False)
            else:
                self.dashboards.move_to_end(account)
            return dashboard

    def require_account(self, handler, path, post):
        account = self.account(self.session_token(handler))
        if path.path.startswith("/api/"):
            if account is None:
                handler.send_json({"error": "Sign in to use your ReelMind library."}, 401)
                return None
            context = handler.headers.get("X-ReelMind-Account")
            if path.path == "/api/evidence/frame":
                context = parse_qs(path.query).get("account", [""])[0]
            if context != self.account_key(account):
                handler.send_json({"error": "The signed-in account changed. Reload the page."}, 409)
                return None
        elif account is None:
            if post:
                handler.send_json({"error": "Sign in to use ReelMind."}, 401)
            else:
                self.redirect(handler, "/account")
            return None
        return account

    def account_markup(self, payload, account):
        key = self.account_key(account).encode("ascii")
        meta = b'<meta name="reelmind-account" content="' + key + b'">'
        if self.fetch_public_reels:
            meta += b'<meta name="reelmind-public-reels" content="enabled">'
        return payload.replace(b"</head>", meta + b"</head>", 1).replace(
            b"</header>", b'<a class="web-account" href="/account">Account</a></header>', 1,
        )

    @staticmethod
    def redirect(handler, path, *, session=None, seconds=0):
        headers = [("Location", path)]
        if session is not None:
            headers.append(("Set-Cookie", f"{COOKIE}={session}; Path=/; Max-Age={seconds}; Secure; HttpOnly; SameSite=Lax"))
        handler.send_data(303, b"", "text/plain; charset=utf-8", headers=headers)

    def account_page(self, handler, *, account=None, message="", status=200):
        key = self.account_key(account) if account else ""
        output = self.account_template.replace("{{account}}", key).replace("{{message}}", escape(message))
        output = output.replace("{{signed_in}}", "" if account else "hidden")
        output = output.replace("{{signed_out}}", "hidden" if account else "")
        output = output.replace("{{drive}}", "" if account and self.drive else "hidden")
        output = output.replace("{{signup}}", "" if self.public_signup else "hidden")
        handler.send_data(status, output.encode(), "text/html; charset=utf-8")

    def storage_ready(self):
        try:
            with closing(sqlite3.connect(self.root / ".readiness.sqlite3", timeout=1)) as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS ready (id INTEGER)")
                db.rollback()
            return True
        except (OSError, sqlite3.Error):
            return False

    def allow_auth_attempt(self, email):
        key = self.account_key(email.casefold())
        with self.lock:
            now = monotonic()
            since, attempts = self.signin_attempts.get(key, (now, 0))
            if now - since >= 60:
                since, attempts = now, 0
            if attempts >= 8:
                return False
            self.signin_attempts[key] = since, attempts + 1
            self.signin_attempts.move_to_end(key)
            if len(self.signin_attempts) > 4096:
                self.signin_attempts.popitem(last=False)
            return True

    @contextmanager
    def upload_slot(self):
        acquired = self.upload_slots.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                self.upload_slots.release()

    def drive_route(self, handler, path, post):
        if self.drive is None or not (path.path in {"/account/drive", "/account/drive/callback"}
                                      or path.path.startswith("/api/drive/")):
            return False
        account = self.require_account(handler, path, post)
        if account is None:
            return True
        try:
            if not post and path.path == "/account/drive":
                page = (ASSETS / "drive-picker.html").read_bytes()
                handler.send_data(200, self.account_markup(page, account), "text/html; charset=utf-8",
                                  content_policy=(
                                      "default-src 'self'; script-src 'self' https://apis.google.com https://www.gstatic.com; "
                                      "frame-src https://docs.google.com https://drive.google.com https://apis.google.com; "
                                      "connect-src 'self' https://apis.google.com https://www.googleapis.com; "
                                      "frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
                                  ))
            elif not post and path.path == "/account/drive/callback":
                args = parse_qs(path.query)
                try:
                    self.drive.finish(account, self.session_token(handler), args.get("state", [""])[0],
                                      args.get("code", [""])[0])
                except (CatalogError, httpx.HTTPError, ValueError):
                    self.account_page(handler, account=account, message="Could not connect Google Drive. Start again.",
                                      status=400)
                else:
                    self.redirect(handler, "/account/drive")
            elif not post and path.path == "/api/drive/status":
                handler.send_json(self.drive.status(account))
            elif post and path.path == "/api/drive/start":
                handler.send_json({"url": self.drive.begin(account, self.session_token(handler))})
            elif post and path.path == "/api/drive/picker":
                handler.send_json(self.drive.picker(account))
            elif post and path.path == "/api/drive/disconnect":
                self.drive.disconnect(account)
                handler.send_json({"connected": False})
            elif post and path.path == "/api/drive/sync":
                handler.send_json(self.drive.sync(account, self.catalog_for(account)))
            elif post and path.path == "/api/drive/select":
                length = int(handler.headers.get("Content-Length", "0"))
                if not 0 < length <= 1024 or handler.headers.get_content_type() != "application/json":
                    raise CatalogError("Choose one or two Instagram Saved JSON files.")
                files = json.loads(handler.rfile.read(length))
                handler.send_json(self.drive.select(account, files, self.catalog_for(account)))
            else:
                handler.send_json({"error": "That Google Drive action could not be found."}, 404)
        except (httpx.HTTPError, KeyError):
            handler.send_json({"error": "Google Drive is temporarily unavailable. Try again shortly."}, 503)
        return True

    def public_route(self, handler, path, post):
        if path == "/healthz" and not post:
            ready = self.storage_ready()
            handler.send_json({"status": "ready" if ready else "storage unavailable"}, 200 if ready else 503)
            return True
        if path == "/account" and not post:
            self.account_page(handler, account=self.account(self.session_token(handler)))
            return True
        if not post or path not in {"/account/sign-in", "/account/sign-up", "/account/sign-out"}:
            return False
        prior = self.session_token(handler)
        if path == "/account/sign-out":
            with self.lock:
                self.sessions.pop(prior, None)
            self.redirect(handler, "/account", session="")
            return True
        if path == "/account/sign-up" and not self.public_signup:
            self.account_page(handler, message="Public sign-up is closed. Sign in with your existing account.",
                              status=403)
            return True
        try:
            length = int(handler.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or handler.headers.get_content_type() != "application/x-www-form-urlencoded":
                raise CatalogError("Send your email and password.")
            fields = parse_qs(handler.rfile.read(length).decode("utf-8"), max_num_fields=2)
            email = fields.get("email", [""])[0].strip()
            password = fields.get("password", [""])[0]
            if not 0 < len(email) <= 254 or not 0 < len(password) <= 256:
                raise CatalogError("Enter your email and password.")
            if not self.allow_auth_attempt(email):
                self.account_page(handler, message="Too many attempts. Wait a minute and try again.", status=429)
                return True
            identity = self.auth.authenticate(email=email, password=password, signup=path.endswith("/sign-up"))
        except CatalogError as exc:
            self.account_page(handler, message=str(exc), status=400)
            return True
        except (httpx.HTTPError, ValueError, TypeError):
            self.account_page(handler, message="Sign-in is temporarily unavailable. Try again shortly.", status=503)
            return True
        if identity is None:
            self.account_page(handler, message="Check your email to confirm your account, then sign in.")
            return True
        account, seconds = identity
        token = token_urlsafe(32)
        with self.lock:
            self.sessions.pop(prior, None)
            self.sessions[token] = (account, monotonic() + seconds)
            if len(self.sessions) > 4096:
                self.sessions.popitem(last=False)
        self.redirect(handler, "/account", session=token, seconds=seconds)
        return True

    def import_attachment(self, handler, account):
        with TemporaryDirectory(prefix="reelmind-web-import-") as directory:
            path = Path(directory) / "export.json"
            self.stage_upload(handler, path, MAX_FILE_BYTES, "application/json",
                              "Choose an Instagram Saved JSON file up to 25 MiB.")
            manifest = scan_exports([path], include_captions=True)
        return self.dashboard_for(account).catalog.import_manifest(manifest)

    def upload_clip(self, handler, account, reel_id):
        dashboard = self.dashboard_for(account)
        if dashboard.known_reel(reel_id) is None:
            raise CatalogError("Choose a reel from your own library.")
        folder = dashboard.uploaded_media_dir
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = folder / f"{reel_id}.mp4"
        with TemporaryDirectory(dir=folder) as directory:
            path = Path(directory) / "upload.mp4"
            self.stage_upload(handler, path, MAX_CLIP_BYTES, "video/mp4", "Choose an MP4 file up to 50 MiB.")
            with path.open("rb") as uploaded:
                if uploaded.read(8)[4:8] != b"ftyp":
                    raise CatalogError("Choose a valid MP4 video.")
            try:
                info = probe_video(path)
            except MediaError:
                raise CatalogError("Choose a readable MP4 video.") from None
            if info["duration_s"] > 600:
                raise CatalogError("Choose a clip of ten minutes or less.")
            with self.lock:
                if target.exists():
                    raise CatalogError("This reel already has an uploaded clip.")
                if sum(1 for _ in folder.glob("*.mp4")) >= MAX_ACCOUNT_CLIPS:
                    raise CatalogError("This account has reached its clip storage limit.")
                path.replace(target)
        return {"reel_id": reel_id, "media_uploaded": True}

    @staticmethod
    def stage_upload(handler, path, limit, content_type, message):
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length <= limit or handler.headers.get_content_type() != content_type:
            raise CatalogError(message)
        with path.open("xb") as output:
            while length:
                part = handler.rfile.read(min(length, 64 * 1024))
                if not part:
                    raise CatalogError("The upload was incomplete. Try again.")
                output.write(part)
                length -= len(part)


def main():
    origin = os.environ.get("REELMIND_WEB_URL", "").rstrip("/")
    auth = SupabaseAuth(os.environ.get("REELMIND_SUPABASE_URL", "").rstrip("/"),
                        os.environ.get("REELMIND_SUPABASE_PUBLISHABLE_KEY", ""), origin + "/account")
    root = Path(os.environ.get("REELMIND_WEB_DATA_DIR", "/library")).resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    drive = DriveSync.from_env(root, origin)
    app = HostedWeb(root, origin, auth, drive=drive,
                    fetch_public_reels=os.environ.get("REELMIND_FETCH_PUBLIC_REELS") == "1",
                    public_signup=os.environ.get("REELMIND_PUBLIC_SIGNUP") == "1")
    with HostedServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), make_handler(hosted=app)) as server:
        background = drive.run_background(app.catalog_for) if drive else None
        try:
            server.serve_forever()
        finally:
            if background:
                background[0].set()
                background[1].join(timeout=3)


if __name__ == "__main__":
    main()
