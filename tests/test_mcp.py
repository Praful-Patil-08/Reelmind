import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    import httpx
    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from starlette.testclient import TestClient

    from src.mcp_server import SCOPE, JWTVerifier, make_server
    from src.plugin_upload import DEFAULT_FILE_HOSTS, UploadError, fetch_export
except ImportError as exc:
    if exc.name not in {"mcp", "jwt", "httpx", "cryptography", "starlette"}:
        raise
    raise unittest.SkipTest("Install requirements-mcp.txt to run the MCP integration tests.") from exc


ISSUER = "https://auth.example.test/"
RESOURCE = "https://reelmind.example.test/mcp"
FILES = [
    {"file_id": "fixture-posts", "download_url": "https://files.oaiusercontent.com/test/posts"},
    {"file_id": "fixture-collections", "download_url": "https://files.oaiusercontent.com/test/collections"},
]
EXPORTS = {
    FILES[0]["download_url"]: [
        {"timestamp": 1700000000, "label_values": [{"label": "URL", "href": "https://instagram.com/reel/SampleA"}]},
        {"timestamp": 1700100000, "label_values": [{"label": "URL", "href": "https://instagram.com/p/SampleB"}]},
    ],
    FILES[1]["download_url"]: [
        {"timestamp": 1700200000, "label_values": [
            {"label": "Name", "value": "Learning Python"},
            {"title": "Media", "dict": [{"dict": [{"href": "https://instagram.com/reel/SampleA"}]}]},
        ]},
    ],
}


class MCPTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        verifier = JWTVerifier(ISSUER, RESOURCE, ISSUER + "keys")
        keys = patch.object(verifier.keys, "get_signing_key_from_jwt",
                            return_value=SimpleNamespace(key=self.key.public_key()))
        self.enterContext(keys)
        server = make_server(self.root, ISSUER, RESOURCE, verifier)
        self.client = self.enterContext(TestClient(server.streamable_http_app(), base_url=RESOURCE.removesuffix("/mcp")))

    def token(self, subject="first-user", **overrides):
        claims = {"iss": ISSUER, "aud": RESOURCE, "sub": subject, "exp": int(time.time()) + 300, "scope": SCOPE}
        return jwt.encode({**claims, **overrides}, self.key, algorithm="RS256", headers={"kid": "fixture"})

    def rpc(self, method, params=None, token=None):
        headers = {"Accept": "application/json, text/event-stream"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        return self.client.post("/mcp", headers=headers,
                                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})

    def tool(self, token, name, arguments=None):
        response = self.rpc("tools/call", {"name": name, "arguments": arguments or {}}, token)
        self.assertEqual(response.status_code, 200)
        result = response.json()["result"]
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]

    def import_fixtures(self, token):
        def respond(request):
            return httpx.Response(200, json=EXPORTS[str(request.url)])

        def fixture_export(client, url, path, allowed_hosts):
            with httpx.Client(transport=httpx.MockTransport(respond)) as transport_client:
                return fetch_export(transport_client, url, path, allowed_hosts)

        with patch("src.plugin_upload.fetch_export", side_effect=fixture_export):
            return self.tool(token, "import_saved_reels", {"files": FILES})

    def test_supabase_consent_and_client_bound_access(self):
        key = ec.generate_private_key(ec.SECP256R1())
        verifier = JWTVerifier(ISSUER, RESOURCE, ISSUER + "keys", algorithm="ES256",
                               supabase_client_id="expected-client")
        settings = {"clientId": "expected-client", "callback": "https://chatgpt.com/connector_platform_oauth_redirect",
                    "issuer": ISSUER.rstrip("/"), "origin": ISSUER.rstrip("/"), "key": "sb_publishable_fixture"}
        server = make_server(self.root, ISSUER, RESOURCE, verifier, consent=settings)
        with patch.object(verifier.keys, "get_signing_key_from_jwt",
                          return_value=SimpleNamespace(key=key.public_key())), TestClient(
                              server.streamable_http_app(), base_url=RESOURCE.removesuffix("/mcp")
                          ) as client:
            page = client.get("/oauth/consent")
            self.assertEqual(page.status_code, 200)
            self.assertIn("Connect ReelMind", page.text)
            self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
            self.assertEqual(page.headers["cache-control"], "no-store")
            metadata = client.get("/.well-known/oauth-protected-resource/mcp")
            self.assertEqual(metadata.json()["scopes_supported"], ["openid"])

            claims = {"iss": ISSUER, "aud": RESOURCE, "sub": "fixture-user", "exp": int(time.time()) + 300,
                      "client_id": "expected-client", "reelmind_access": True}
            for overrides, code in [({}, 200), ({"client_id": "other", "azp": "expected-client"}, 401),
                                    ({"reelmind_access": "true"}, 401), ({"aud": "authenticated"}, 401),
                                    ({"exp": int(time.time()) - 10}, 401)]:
                with self.subTest(overrides=overrides):
                    token = jwt.encode({**claims, **overrides}, key, algorithm="ES256", headers={"kid": "fixture"})
                    response = client.post("/mcp", headers={"Accept": "application/json, text/event-stream",
                                                            "Authorization": "Bearer " + token},
                                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                    self.assertEqual(response.status_code, code)
                    if code == 200:
                        tools = response.json()["result"]["tools"]
                        uploaded = next(tool for tool in tools if tool["name"] == "import_saved_reels")
                        self.assertEqual(uploaded["_meta"]["securitySchemes"][0]["scopes"], ["openid"])

    def test_contact_and_oauth_guard(self):
        metadata = self.client.get("/.well-known/oauth-protected-resource/mcp")
        self.assertEqual(metadata.json()["resource"], RESOURCE)
        self.assertEqual(metadata.json()["authorization_servers"], [ISSUER])
        self.assertEqual(self.rpc("tools/list").status_code, 401)
        self.assertEqual(self.rpc("tools/list", token=self.token(aud="https://other.example.test")).status_code, 401)
        self.assertEqual(self.rpc("tools/list", token=self.token(iss="https://other.example.test/")).status_code, 401)
        self.assertEqual(self.rpc("tools/list", token=self.token(scope="profile")).status_code, 403)

        tools = self.rpc("tools/list", token=self.token()).json()["result"]["tools"]
        self.assertEqual({tool["name"] for tool in tools}, {
            "import_saved_reels", "import_reel_evidence", "list_saved_reels", "search_reels", "get_reel", "recall_reel", "record_feedback",
            "get_reel_knowledge", "list_pending_reels", "get_reel_evidence", "save_insight", "get_saved_insights",
            "list_collections", "create_collection", "add_to_collection", "remove_from_collection",
        })
        upload = next(tool for tool in tools if tool["name"] == "import_saved_reels")
        self.assertEqual(upload["_meta"]["openai/fileParams"], ["files"])
        schema = upload["inputSchema"]["$defs"]["ChatGPTFile"]
        self.assertEqual(set(schema["required"]), {"download_url", "file_id"})
        self.assertEqual(set(schema["properties"]), {"download_url", "file_id", "mime_type", "file_name"})

    def test_import_search_pagination_and_account_isolation(self):
        first = self.token()
        initial = self.import_fixtures(first)
        repeated = self.import_fixtures(first)
        self.assertEqual(initial["new_posts"], 2)
        self.assertEqual(repeated["new_posts"], 0)
        self.assertEqual(repeated["library_total"], 2)
        page = self.tool(first, "list_saved_reels", {"limit": 1})
        self.assertIsNotNone(page["next_cursor"])
        following = self.tool(first, "list_saved_reels", {"cursor": page["next_cursor"], "limit": 1})
        self.assertEqual(following["items"][0]["reel_id"], "SampleB")
        hits = self.tool(first, "search_reels", {"query": "python", "collection": "LEARNING PYTHON"})
        self.assertEqual([item["reel_id"] for item in hits["items"]], ["SampleA"])
        detail = self.tool(first, "get_reel", {"reel_id": "SampleA"})
        self.assertEqual(detail["reel"]["collection_count"], 1)
        dated = self.tool(first, "list_saved_reels", {"saved_after": "2023-11-15"})
        self.assertEqual([item["reel_id"] for item in dated["items"]], ["SampleB"])

        second = self.token("second-user")
        self.assertEqual(self.tool(second, "list_saved_reels")["items"], [])
        self.assertEqual(self.tool(second, "search_reels", {"query": "python"})["items"], [])
        self.assertIsNone(self.tool(second, "get_reel", {"reel_id": "SampleA"})["reel"])

    def test_compact_evidence_and_private_insights(self):
        first, second = self.token(), self.token("other")
        self.import_fixtures(first)
        pack = self.tool(first, "get_reel_evidence", {"query": "python"})
        self.assertEqual(pack["with_media_text"], 0)
        self.assertEqual(pack["items"], [])
        args = {"title": "Example", "body": "Synthetic note", "reel_ids": ["SampleA"]}
        note = self.tool(first, "save_insight", args)
        self.assertEqual(note, self.tool(first, "save_insight", args))
        self.assertEqual(self.tool(first, "get_saved_insights")["items"], [note])
        self.assertFalse(self.tool(second, "get_saved_insights")["items"])
        response = self.rpc("tools/call", {"name": "save_insight", "arguments": args}, second)
        self.assertTrue(response.json()["result"]["isError"])

    def test_imported_clip_to_cited_answer(self):
        first = self.token()
        self.import_fixtures(first)
        payload = {"format": "reelmind-evidence-v1", "items": [{
            "reel_id": "SampleA", "transcript_text": "AI agents use tools", "ocr_text": "",
            "segments": [{"text": "AI agents use tools", "start_s": 2, "end_s": 4}]}]}

        def staged(client, url, path, hosts, **kwargs):
            path.write_text(json.dumps(payload))

        with patch("src.evidence_transfer.fetch_export", side_effect=staged):
            summary = self.tool(first, "import_reel_evidence", {"files": FILES[:1]})
        self.assertEqual(summary["added"], 1)
        pack = self.tool(first, "get_reel_evidence", {"query": "AI agents"})
        self.assertEqual(pack["items"][0]["at_s"], 2)
        self.assertEqual(pack["items"][0]["url"], "https://www.instagram.com/reel/SampleA/")
        self.assertEqual(self.tool(self.token("other"), "get_reel_evidence", {"query": "AI agents"})["items"], [])

    def test_recall_feedback_is_private(self):
        first, second = self.token(), self.token("other")
        self.import_fixtures(first)
        self.import_fixtures(second)
        args = {"query": "my nickname"}
        self.assertEqual(self.tool(first, "record_feedback", {**args, "reel_id": "SampleA", "vote": 1})["vote"], 1)
        self.assertEqual(self.tool(first, "recall_reel", args)["items"][0]["reel_id"], "SampleA")
        self.assertEqual(self.tool(second, "recall_reel", args)["items"], [])

    def test_personal_collections_keep_search_and_import_in_sync(self):
        first = self.token()
        self.import_fixtures(first)
        imported = self.tool(first, "list_collections", {"origin": "imported"})["items"][0]
        namesake = self.tool(first, "create_collection", {"name": imported["name"]})["collection"]
        self.assertNotEqual(namesake["collection_id"], imported["collection_id"])
        added = self.tool(first, "create_collection", {"name": "Weekend Lab"})
        collection_id = added["collection"]["collection_id"]
        repeated = self.tool(first, "create_collection", {"name": " weekend lab "})
        self.assertTrue(added["created"])
        self.assertFalse(repeated["created"])
        self.assertEqual(repeated["collection"]["collection_id"], collection_id)

        args = {"collection_id": collection_id, "reel_id": "SampleA"}
        self.assertTrue(self.tool(first, "add_to_collection", args)["changed"])
        self.assertFalse(self.tool(first, "add_to_collection", args)["changed"])
        self.assertEqual(self.import_fixtures(first)["new_posts"], 0)
        personal = self.tool(first, "list_collections", {"origin": "personal"})["items"]
        self.assertEqual([item["reel_count"] for item in personal], [0, 1])
        hits = self.tool(first, "search_reels", {"query": "weekend", "collection_id": collection_id})
        self.assertEqual([item["reel_id"] for item in hits["items"]], ["SampleA"])

        cannot_edit = self.rpc("tools/call", {"name": "remove_from_collection", "arguments": {
            "collection_id": imported["collection_id"], "reel_id": "SampleA",
        }}, first).json()["result"]
        self.assertTrue(cannot_edit["isError"])
        other = self.token("second-user")
        self.assertEqual(self.tool(other, "list_collections")["items"], [])
        cannot_edit = self.rpc("tools/call", {"name": "remove_from_collection", "arguments": args}, other)
        self.assertTrue(cannot_edit.json()["result"]["isError"])

        self.assertTrue(self.tool(first, "remove_from_collection", args)["changed"])
        self.assertFalse(self.tool(first, "remove_from_collection", args)["changed"])
        self.assertEqual(self.tool(first, "search_reels", {"query": "weekend"})["items"], [])
        self.assertEqual(self.tool(first, "get_reel", {"reel_id": "SampleA"})["reel"]["collections"],
                         [imported["name"]])


class UploadTests(unittest.TestCase):
    def test_rejects_redirect_to_unapproved_host(self):
        requests = []

        def respond(request):
            requests.append(str(request.url))
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/private"})

        with tempfile.TemporaryDirectory() as folder, httpx.Client(transport=httpx.MockTransport(respond)) as client:
            output = Path(folder) / "test.json"
            with self.assertRaises(UploadError):
                fetch_export(client, FILES[0]["download_url"], output, DEFAULT_FILE_HOSTS)
            self.assertFalse(output.exists())
        self.assertEqual(requests, [FILES[0]["download_url"]])

    def test_stream_enforces_size_without_content_length(self):
        class Stream(httpx.SyncByteStream):
            def __iter__(self):
                yield b"[" + b" " * 70_000 + b"]"

        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=Stream()))
        with tempfile.TemporaryDirectory() as folder, httpx.Client(transport=transport) as client:
            with patch("src.plugin_upload.MAX_FILE_BYTES", 60_000), self.assertRaisesRegex(UploadError, "smaller"):
                fetch_export(client, FILES[0]["download_url"], Path(folder) / "test.json", DEFAULT_FILE_HOSTS)


class LocalMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_import_and_edit_over_stdio(self):
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder) / "raw"
            raw.mkdir()
            source = raw / "saved_posts.json"
            source.write_text(json.dumps(EXPORTS[FILES[0]["download_url"]]), encoding="utf-8")
            before = source.read_bytes()
            server = StdioServerParameters(
                command=sys.executable,
                args=["-c", "from pathlib import Path; from sys import argv; "
                      "from src.mcp_server import make_local_server; "
                      "make_local_server(Path(argv[1]), Path(argv[2])).run(transport='stdio')",
                      str(raw), str(Path(folder) / "catalog")],
                cwd=Path(__file__).resolve().parents[1],
            )
            async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                import_tool = next(tool for tool in tools if tool.name == "import_saved_reels")
                self.assertEqual(import_tool.inputSchema["properties"], {})
                first = await session.call_tool("import_saved_reels")
                repeated = await session.call_tool("import_saved_reels")
                self.assertEqual(first.structuredContent["new_posts"], 2)
                self.assertEqual(repeated.structuredContent["new_posts"], 0)
                created = await session.call_tool("create_collection", {"name": "Read Later"})
                collection_id = created.structuredContent["collection"]["collection_id"]
                await session.call_tool("add_to_collection", {"collection_id": collection_id, "reel_id": "SampleA"})
                search = await session.call_tool("search_reels", {"query": "later"})
                self.assertEqual([item["reel_id"] for item in search.structuredContent["items"]], ["SampleA"])
            self.assertEqual(source.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
