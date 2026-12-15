import io
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from src.dashboard import make_handler
from src.hosted_web import HostedWeb, SupabaseAuth
from src.web_drive import DriveSync, SCOPE


ORIGIN = "https://reelmind.example.com"
AUTH_ORIGIN = "https://auth.example.com"
FIRST = "00000000-0000-4000-8000-000000000001"
SECOND = "00000000-0000-4000-8000-000000000002"


class Connection:
    def __init__(self, request):
        self.request = io.BytesIO(request)
        self.response = io.BytesIO()

    def makefile(self, *_args):
        return self.request

    def sendall(self, data):
        self.response.write(data)

    def settimeout(self, _timeout):
        pass


class HostedWebTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.provider_calls = []

        def provider(request):
            body = json.loads(request.content)
            self.provider_calls.append(request.url.path)
            self.assertEqual(request.headers["apikey"], "sb_publishable_fixture")
            if request.url.path == "/auth/v1/signup":
                self.assertEqual(request.url.params["redirect_to"], ORIGIN + "/account")
                return httpx.Response(200, json={"id": FIRST})
            self.assertEqual(request.url.params["grant_type"], "password")
            if body["password"] != "synthetic-password":
                return httpx.Response(400, json={"error": "fixture error"})
            subject = FIRST if body["email"] == "first@example.test" else SECOND
            return httpx.Response(200, json={
                "access_token": "provider-token-should-stay-server-side",
                "expires_in": 3600,
                "user": {"id": subject, "email_confirmed_at": "2026-01-01T00:00:00Z"},
            })

        self.auth = SupabaseAuth(AUTH_ORIGIN, "sb_publishable_fixture", ORIGIN + "/account",
                                 transport=httpx.MockTransport(provider))
        self.app = HostedWeb(Path(self.directory), ORIGIN, self.auth, public_signup=True)
        self.addCleanup(self.app.pool.shutdown)
        self.handler = make_handler(hosted=self.app)

    def request(self, method, path, *, body=b"", headers=None):
        host = {"Host": "reelmind.example.com", "Content-Length": str(len(body))}
        if method == "POST":
            host["Origin"] = ORIGIN
        host.update(headers or {})
        head = f"{method} {path} HTTP/1.0\r\n"
        head += "".join(f"{key}: {value}\r\n" for key, value in host.items())
        connection = Connection(head.encode() + b"\r\n" + body)
        self.handler(connection, ("127.0.0.1", 10000), SimpleNamespace(server_port=8000))
        prefix, _, content = connection.response.getvalue().partition(b"\r\n\r\n")
        lines = prefix.decode().split("\r\n")
        response_headers = dict(line.split(": ", 1) for line in lines[1:])
        return int(lines[0].split()[1]), response_headers, content

    def credentials(self, route, email="first@example.test", password="synthetic-password"):
        body = urlencode({"email": email, "password": password}).encode()
        return self.request("POST", "/account/" + route, body=body,
                            headers={"Content-Type": "application/x-www-form-urlencoded"})

    def login(self, email, subject):
        code, headers, body = self.credentials("sign-in", email)
        self.assertEqual(code, 303)
        self.assertEqual(headers["Location"], "/account")
        self.assertIn("Secure; HttpOnly; SameSite=Lax", headers["Set-Cookie"])
        self.assertNotIn("provider-token", headers["Set-Cookie"])
        self.assertEqual(body, b"")
        return {"Cookie": headers["Set-Cookie"].split(";", 1)[0],
                "X-ReelMind-Account": self.app.account_key(subject)}

    def test_account_gate_signup_and_logout(self):
        self.assertEqual(self.request("GET", "/")[0:1], (303,))
        self.assertEqual(self.request("GET", "/api/posts")[0], 401)
        self.assertEqual(self.request("GET", "/healthz")[0], 200)
        self.assertEqual(self.request("GET", "/account", headers={"Host": "wrong.example.com"})[0], 403)
        self.assertEqual(self.credentials("sign-in", password="incorrect")[0], 400)
        status, headers, page = self.credentials("sign-up")
        self.assertEqual(status, 200)
        self.assertIn(b"Check your email", page)
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual(self.provider_calls, ["/auth/v1/token", "/auth/v1/signup"])
        identity = self.login("first@example.test", FIRST)
        self.assertEqual(self.request("POST", "/account/sign-out", headers={**identity, "Origin": "https://other.test"})[0], 403)
        self.assertEqual(self.request("POST", "/account/sign-out", headers=identity)[0], 303)
        self.assertEqual(self.request("GET", "/api/posts", headers=identity)[0], 401)

    def test_release_gates_limit_signup_and_report_storage_and_upload_failures(self):
        self.app.public_signup = False
        self.assertEqual(self.credentials("sign-up")[0], 403)
        self.assertEqual(self.provider_calls, [])
        with patch("src.hosted_web.sqlite3.connect", side_effect=OSError("fixture")):
            self.assertEqual(self.request("GET", "/healthz")[0], 503)
        for _ in range(8):
            self.assertEqual(self.credentials("sign-in", password="wrong")[0], 400)
        self.assertEqual(self.credentials("sign-in", email="FIRST@example.test", password="wrong")[0], 429)
        second = self.login("second@example.test", SECOND)
        with self.app.upload_slot(), self.app.upload_slot():
            self.assertEqual(self.request("POST", "/api/import", body=b"[]", headers={
                **second, "Content-Type": "application/json",
            })[0], 503)

    def test_hosted_library_endpoint_contracts(self):
        first = self.login("first@example.test", FIRST)
        export = [{
            "timestamp": 1700000000,
            "label_values": [{"label": "URL", "href": "https://instagram.com/reel/Snapshot/"},
                             {"label": "Caption", "value": "A shayari notebook"}],
        }]

        def call(path, payload=None, code=200):
            headers = first if payload is None else {**first, "Content-Type": "application/json"}
            method = "GET" if payload is None else "POST"
            body = b"" if payload is None else json.dumps(payload).encode()
            status, response_headers, content = self.request(method, path, body=body, headers=headers)
            self.assertEqual(status, code, (method, path, content))
            self.assertIn("application/json", response_headers["Content-Type"])
            return json.loads(content)

        self.assertEqual(call("/api/import", export)["new_posts"], 1)
        self.assertEqual(call("/api/state")["recent"][0]["reel_id"], "Snapshot")
        self.assertEqual(call("/api/ask", {"prompt": "Find shayari"})["items"][0]["reel_id"], "Snapshot")
        self.assertEqual(call("/api/recall", {"query": "shayari"})["items"][0]["reel_id"], "Snapshot")
        self.assertEqual(call("/api/enrich", {"query": "shayari"}, 202)["jobs"], [])
        call("/api/feedback", {"query": "shayari", "reel_id": "Snapshot", "vote": 1})
        self.assertEqual(call("/api/study", {"scope": "archive", "prompt": "shayari"})["total"], 1)
        self.assertEqual(call("/api/agent", {"scope": "homepage", "prompt": "Find shayari"})["result"]["total"], 1)
        note = call("/api/ideas", {"body": "Synthetic release audit note"}, 201)
        self.assertEqual(call("/api/ideas")["items"][0]["id"], note["id"])
        added = call("/api/ask", {"prompt": "Create a collection called Release Audit"})
        collection = added["items"][0]["collection_id"]
        self.assertEqual(call("/api/collections")["items"][0]["collection_id"], collection)
        self.assertTrue(call("/api/membership", {"collection_id": collection, "reel_id": "Snapshot",
                                                "add": True})["in_collection"])
        self.assertEqual(len(call(f"/api/posts?collection_id={collection}")["items"]), 1)
        self.assertFalse(call("/api/membership", {"collection_id": collection, "reel_id": "Snapshot",
                                                 "add": False})["in_collection"])
        self.assertEqual(call("/api/analyze?reel_id=Snapshot")["status"], "idle")
        self.assertEqual(call("/api/analyze/batch", {"reel_ids": ["Snapshot"], "start": True})["pending"], 0)
        call("/api/analyze", {"reel_id": "Snapshot"}, 400)
        self.assertFalse(call("/api/evidence?reel_id=Snapshot")["media_uploaded"])
        call("/api/evidence/frame?reel_id=Snapshot&account=" + first["X-ReelMind-Account"], code=404)
        self.assertEqual(call("/api/metrics")["recall_requests"], 1)
        call("/api/missing", code=404)
        call("/api/study", {"scope": "unknown", "prompt": "test"}, 400)

    def test_upload_search_and_browser_account_isolation(self):
        first = self.login("first@example.test", FIRST)
        second = self.login("second@example.test", SECOND)
        context = first["X-ReelMind-Account"]
        status, _, page = self.request("GET", "/", headers=first)
        self.assertEqual(status, 200)
        self.assertIn(context.encode(), page)
        self.assertIn(b"Curiosity", page)
        rows = [{"label_values": [{"label": "URL", "href": f"https://{host}/reel/Example/?tag=synthetic"},
                                  {"label": "Caption", "value": "Synthetic shayari caption"}]}
                for host in ("www.instagram.com", "m.instagram.com")]
        upload = {**first, "Content-Type": "application/json"}
        self.assertEqual(self.request("POST", "/api/import", body=b"{}", headers=upload)[0], 400)
        for expected in (1, 0):
            status, _, body = self.request("POST", "/api/import", body=json.dumps(rows).encode(), headers=upload)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["new_posts"], expected)
        status, _, result = self.request("GET", "/api/posts?query=shayari", headers=first)
        self.assertEqual(status, 200)
        self.assertEqual([post["reel_id"] for post in json.loads(result)["items"]], ["Example"])
        self.assertEqual(json.loads(self.request("GET", "/api/posts?query=shayari", headers=second)[2])["items"], [])
        stale_tab = {**second, "X-ReelMind-Account": context}
        self.assertEqual(self.request("GET", "/api/posts", headers=stale_tab)[0], 409)
        self.assertEqual(self.request("GET", "/api/evidence/frame?account=" + context + "&reel_id=Example",
                                      headers=second)[0], 409)

        self.app = HostedWeb(Path(self.directory), ORIGIN, self.auth)
        self.addCleanup(self.app.pool.shutdown)
        self.handler = make_handler(hosted=self.app)
        self.assertEqual(self.request("GET", "/api/posts", headers=first)[0], 401)
        first = self.login("first@example.test", FIRST)
        self.assertEqual(len(json.loads(self.request("GET", "/api/posts", headers=first)[2])["items"]), 1)

    def test_drive_oauth_is_bound_to_the_browser_and_syncs_only_changed_exports(self):
        version = "1"
        media_requests = []

        def provider(request):
            if request.url.host == "oauth2.googleapis.com":
                fields = parse_qs(request.content.decode())
                if fields["grant_type"] == ["authorization_code"]:
                    self.assertEqual(fields["code"], ["fixture-code"])
                    self.assertTrue(fields["code_verifier"])
                    return httpx.Response(200, json={"scope": SCOPE, "refresh_token": "fixture-refresh"})
                self.assertEqual(fields["refresh_token"], ["fixture-refresh"])
                return httpx.Response(200, json={"access_token": "fixture-access"})
            self.assertEqual(request.url.host, "www.googleapis.com")
            self.assertEqual(request.url.path, "/drive/v3/files/selected-export")
            self.assertEqual(request.headers["Authorization"], "Bearer fixture-access")
            if request.url.params.get("alt") == "media":
                media_requests.append(version)
                reels = ["FirstReel"] if version == "1" else ["FirstReel", "SecondReel"]
                return httpx.Response(200, json=[{"label_values": [{
                    "label": "URL", "href": f"https://www.instagram.com/reel/{reel}/",
                }]} for reel in reels])
            return httpx.Response(200, json={
                "name": "saved_posts.json", "version": version, "size": "100",
                "capabilities": {"canDownload": True},
            })

        self.app.drive = DriveSync(Path(self.directory), ORIGIN,
                                   ("fixture-id", "fixture-secret", "picker-key", "1234", Fernet.generate_key()),
                                   transport=httpx.MockTransport(provider))
        first = self.login("first@example.test", FIRST)
        second = self.login("second@example.test", SECOND)
        _, _, content = self.request("POST", "/api/drive/start", headers=first)
        params = parse_qs(urlsplit(json.loads(content)["url"]).query)
        self.assertEqual(params["scope"], [SCOPE])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        callback = "/account/drive/callback?" + urlencode({"state": params["state"][0], "code": "fixture-code"})
        self.assertEqual(self.request("GET", callback, headers=second)[0], 400)
        self.assertEqual(self.request("GET", callback, headers=first)[0], 303)
        self.assertEqual(self.request("GET", callback, headers=first)[0], 400)
        self.assertNotIn(b"fixture-refresh", self.app.drive.db_path.read_bytes())
        picker = json.loads(self.request("POST", "/api/drive/picker", headers=first)[2])
        self.assertEqual(picker["access_token"], "fixture-access")
        self.assertNotIn("refresh_token", picker)
        request = {**first, "Content-Type": "application/json"}
        _, _, result = self.request("POST", "/api/drive/select", headers=request, body=b'["selected-export"]')
        self.assertEqual(json.loads(result)["new_posts"], 1)
        _, _, result = self.request("POST", "/api/drive/sync", headers=first)
        self.assertEqual(json.loads(result)["new_posts"], 0)
        self.assertEqual(media_requests, ["1"])
        version = "2"
        with self.app.drive.database() as db:
            db.execute("UPDATE drive_connections SET checked_at = 0 WHERE account = ?", (FIRST,))
        stop, worker = self.app.drive.run_background(self.app.catalog_for)
        try:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and self.app.catalog_for(FIRST).get("SecondReel") is None:
                time.sleep(0.01)
            self.assertIsNotNone(self.app.catalog_for(FIRST).get("SecondReel"))
        finally:
            stop.set()
            worker.join(timeout=3)
        self.assertEqual(media_requests, ["1", "2"])
        self.assertFalse(json.loads(self.request("GET", "/api/drive/status", headers=second)[2])["connected"])
        self.assertEqual(json.loads(self.request("GET", "/api/posts", headers=second)[2])["items"], [])
        self.assertEqual(self.request("POST", "/api/drive/disconnect", headers=first)[0], 200)
        self.assertEqual(len(json.loads(self.request("GET", "/api/posts", headers=first)[2])["items"]), 2)

    def test_public_video_download_uses_catalog_url_without_account_cookies(self):
        self.app.fetch_public_reels = True
        first = self.login("first@example.test", FIRST)
        saved = b'[{"label_values":[{"label":"URL","href":"https://instagram.com/reel/Example/?fixture=1"}]}]'
        self.assertEqual(self.request("POST", "/api/import", body=saved,
                                      headers={**first, "Content-Type": "application/json"})[0], 200)
        dashboard = self.app.dashboard_for(FIRST)
        with patch("src.dashboard.extract_one") as extract:
            extract.return_value = None
            dashboard._extract("Example", lambda *_: None)
        self.assertEqual(extract.call_args.args[1]["url"], "https://www.instagram.com/reel/Example/")
        self.assertIsNone(extract.call_args.kwargs["cookies"])
        self.assertEqual(extract.call_args.kwargs["max_download_bytes"], 50 * 1024 * 1024)
        self.assertNotIn("local_file", extract.call_args.kwargs)
        _, _, report = self.request("GET", "/api/evidence?reel_id=Example", headers=first)
        self.assertTrue(json.loads(report)["can_download"])
        self.assertFalse(json.loads(report)["media_uploaded"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe") and shutil.which("tesseract"),
                         "Install the web image's media tools to test hosted analysis.")
    def test_uploaded_clip_is_private_and_processed_by_the_existing_worker(self):
        first = self.login("first@example.test", FIRST)
        second = self.login("second@example.test", SECOND)
        export = json.dumps([{
            "label_values": [{"label": "URL", "href": "https://www.instagram.com/reel/Example/"}],
        }]).encode()
        for identity in (first, second):
            self.assertEqual(self.request("POST", "/api/import", body=export,
                                          headers={**identity, "Content-Type": "application/json"})[0], 200)
        clip = Path(self.directory) / "fixture.mp4"
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=144x240:d=1",
            "-an", "-c:v", "mpeg4", str(clip),
        ], check=True, timeout=10)
        headers = {**first, "Content-Type": "video/mp4"}
        self.assertEqual(self.request("POST", "/api/media?reel_id=Example", body=b"not an mp4", headers=headers)[0], 400)
        self.assertEqual(self.request("POST", "/api/media?reel_id=Example", body=clip.read_bytes(), headers=headers)[0], 201)
        self.assertEqual(self.request("POST", "/api/media?reel_id=Example", body=clip.read_bytes(), headers=headers)[0], 400)
        url = "/api/evidence?reel_id=Example"
        self.assertFalse(json.loads(self.request("GET", url, headers=second)[2])["media_uploaded"])
        self.assertEqual(self.request("POST", "/api/analyze", body=b'{"reel_id":"Example"}',
                                      headers={**first, "Content-Type": "application/json"})[0], 202)
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            report = json.loads(self.request("GET", url, headers=first)[2])
            if report["analysis"]["status"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(report["analysis"]["status"], "completed", report)
        self.assertEqual(self.request("GET", report["frame"]["url"], headers=first)[0], 200)
        self.assertEqual(self.request("GET", report["frame"]["url"], headers=second)[0], 409)
        other_report = json.loads(self.request("GET", url, headers=second)[2])
        self.assertIsNone(other_report.get("frame"))
