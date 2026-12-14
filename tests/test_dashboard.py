import json
import tempfile
import threading
import time
import unittest
from datetime import date
from email.parser import Parser
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.catalog import local_catalog
from src.dashboard import Dashboard, fix_mojibake, make_handler
from src.extractor import write_evidence_report
from src.media import MediaError
from src.parser import scan_exports


class DashboardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        raw = root / "raw"
        raw.mkdir()
        source = raw / "saved_posts.json"
        source.write_text(json.dumps([
            {"timestamp": 1700000000, "label_values": [
                {"label": "URL", "href": "https://www.instagram.com/reel/SampleA/"},
                {"label": "Caption", "value": "A beginner tutorial on AI agents, embeddings, and retrieval."},
            ]},
            {"timestamp": 1700100000, "label_values": [
                {"label": "URL", "href": "https://www.instagram.com/p/SampleB/"},
            ]},
        ]), encoding="utf-8")
        self.catalog = local_catalog(root / "index")
        self.dashboard = Dashboard(self.catalog, raw)
        self.addCleanup(self.dashboard._analysis_pool.shutdown, wait=True)
        self.dashboard.import_exports()

    def test_search_uses_real_caption_and_saved_date(self):
        answer = self.dashboard.ask("Find reels about AI")
        self.assertEqual(answer["total"], 1)
        self.assertEqual(answer["items"][0]["reel_id"], "SampleA")
        self.assertIn("embeddings", answer["items"][0]["caption"])
        self.assertEqual(self.dashboard.ask("show my AI reels")["total"], 1)
        dated = self.dashboard.ask("What did I save this month?", today=date(2023, 11, 20))
        self.assertEqual(dated["total"], 2)
        self.assertEqual(dated["items"][0]["reel_id"], "SampleB")
        self.assertEqual(self.dashboard.ask("Find reels about ceramics")["items"], [])

    def test_scoped_prompts_search_notes_and_read_valid_reel_evidence(self):
        library = self.dashboard
        archive = library.scoped_prompt({"scope": "archive", "prompt": "Find reels about embeddings"})
        self.assertEqual([item["reel_id"] for item in archive["items"]], ["SampleA"])
        self.assertEqual(library.scoped_prompt({"scope": "archive", "prompt": "Create a collection called Scratch"})["kind"], "posts")
        self.assertEqual(library.catalog.list_collections()["items"], [])

        notes = library.scoped_prompt({"scope": "ideas", "prompt": "Save a note: Robotics can use camera feedback."})
        result = library.scoped_prompt({"scope": "ideas", "prompt": "Summarize my notes about robotics"})
        self.assertEqual([item["id"] for item in result["items"]], [notes["saved"]["id"]])
        self.assertEqual(result["highlights"][0]["text"], "Robotics can use camera feedback.")

        request = {"scope": "observatory", "prompt": "What does the reel say about feedback?",
                   "reel_ids": ["SampleA", "SampleB"]}
        self.assertEqual(library.scoped_prompt(request)["missing"], ["SampleA", "SampleB"])
        destination = library.evidence.root / "SampleA"
        destination.mkdir(parents=True)
        report = {"schema_version": 1, "reel_shortcode": "SampleA",
                  "source_url": "https://www.instagram.com/reel/SampleA/",
                  "speech": {"status": "complete", "segments": [
                      {"start_s": 3, "end_s": 5, "text": "Feedback helps detect drift."},
                  ]}, "ocr": {"status": "complete", "text": ""}}
        path = destination / "analysis.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        result = library.scoped_prompt(request)
        self.assertEqual(result["missing"], ["SampleB"])
        self.assertEqual(result["items"][0]["at_s"], 3)
        self.assertEqual(result["items"][0]["text"], "Feedback helps detect drift.")

        report["source_url"] = "https://www.instagram.com/reel/SampleB/"
        path.write_text(json.dumps(report), encoding="utf-8")
        self.assertEqual(library.evidence.report("SampleA")["state"], "unavailable")

    def test_linked_collections_refresh_and_keep_index_on_failure(self):
        raw = self.dashboard.raw
        linked = raw.parent / "synced" / "saved_collections.json"
        linked.parent.mkdir()

        def write_collection(path, *shortcodes):
            path.write_text(json.dumps([{"label_values": [
                {"label": "Name", "value": "Synced collection"},
                {"title": "Media", "dict": [
                    {"dict": [{"href": f"https://www.instagram.com/reel/{shortcode}/"}]}
                    for shortcode in shortcodes
                ]},
            ]}]), encoding="utf-8")

        write_collection(raw / "saved_collections.json", "OldLocalCopy")
        write_collection(linked, "SyncedFirst")
        dashboard = Dashboard(self.catalog, raw, collections_path=linked)
        dashboard.refresh_linked_exports()
        self.assertIsNone(self.catalog.get("OldLocalCopy"))
        self.assertIsNotNone(self.catalog.get("SampleA"))
        self.assertEqual(self.catalog.get("SyncedFirst")["collections"], ["Synced collection"])
        self.assertIsNone(dashboard.import_exports(only_if_changed=True))

        write_collection(linked, "SyncedFirst", "SyncedNext")
        dashboard.refresh_linked_exports()
        self.assertEqual(self.catalog.get("SyncedNext")["collections"], ["Synced collection"])

        linked.write_text("[", encoding="utf-8")
        dashboard.refresh_linked_exports()
        self.assertIsNotNone(dashboard.state()["import_problem"])
        self.assertIsNotNone(self.catalog.get("SyncedNext"))

        write_collection(linked, "SyncedFirst", "SyncedNext", "SyncedRecovered")
        dashboard.refresh_linked_exports()
        self.assertIsNone(dashboard.state()["import_problem"])
        self.assertIsNotNone(self.catalog.get("SyncedRecovered"))

    def test_daily_exports_skip_imported_folders_and_retry_unreadable_ones(self):
        root = self.dashboard.raw.parent / "daily"

        def export(date, *, nested=True):
            folder = root / f"instagram-example-{date}-export"
            if nested:
                folder /= "your_instagram_activity/saved"
            folder.mkdir(parents=True)
            return folder / "saved_collections.json"

        def write(path, *shortcodes):
            path.write_text(json.dumps([{"label_values": [
                {"label": "Name", "value": "Daily finds"},
                {"title": "Media", "dict": [
                    {"dict": [{"href": f"https://www.instagram.com/reel/{shortcode}/"}]}
                    for shortcode in shortcodes
                ]},
            ]}]), encoding="utf-8")

        write(export("2026-12-06"), "SampleA", "DailyOne")
        write(export("2026-12-07", nested=False), "SampleA", "DailyOne", "DailyTwo")
        unreadable = export("2026-12-08")
        unreadable.write_text("[", encoding="utf-8")
        dashboard = Dashboard(self.catalog, self.dashboard.raw, exports_dir=root)

        result = dashboard.import_exports()
        self.assertEqual((result["new_posts"], result["files_scanned"]), (2, 2))
        self.assertEqual(len(self.catalog.imported_export_revisions()), 2)
        self.assertIsNotNone(dashboard.state()["import_problem"])
        self.assertEqual(self.catalog.get("SampleA")["collections"], ["Daily finds"])

        write(unreadable, "SampleA", "DailyOne", "DailyTwo", "DailyThree")
        restarted = Dashboard(self.catalog, self.dashboard.raw, exports_dir=root)
        with patch("src.snapshot_exports.scan_exports", wraps=scan_exports) as scan:
            with patch.object(self.catalog, "reindex", wraps=self.catalog.reindex) as reindex:
                result = restarted.import_exports()
            self.assertEqual(reindex.call_count, 1)
            scan.assert_called_once_with([unreadable], include_captions=True)
            self.assertEqual((result["new_posts"], result["files_scanned"]), (1, 1))
            scan.reset_mock()
            self.assertEqual(restarted.import_exports()["new_posts"], 0)
            scan.assert_not_called()
        self.assertIsNone(restarted.state()["import_problem"])
        self.assertEqual(restarted.ask("Show posts in collection Daily finds")["total"], 4)

    def test_chat_collection_changes_use_shared_library(self):
        created = self.dashboard.ask("Create a collection called Research Notes")
        self.assertEqual(created["items"][0]["origin"], "personal")
        self.dashboard.ask("Add SampleA to collection Research Notes")
        grouped = self.dashboard.ask("Show posts in collection Research Notes")
        self.assertEqual(grouped["total"], 1)
        self.assertEqual(self.catalog.get("SampleA")["collections"], ["Research Notes"])
        self.dashboard.ask("Remove SampleA from Research Notes")
        self.assertEqual(self.dashboard.ask("Show posts in collection Research Notes")["total"], 0)
        self.assertIsNotNone(self.catalog.get("SampleA"))

    def test_learning_question_keeps_topic_and_ranks_tutorials_first(self):
        path = self.dashboard.raw / "saved_posts.json"
        posts = json.loads(path.read_text())
        posts.append({"timestamp": 1700200000, "label_values": [
            {"label": "URL", "href": "https://www.instagram.com/reel/SampleC/"},
            {"label": "Caption", "value": "A new AI agent is shipping tomorrow."},
        ]})
        path.write_text(json.dumps(posts))
        self.dashboard.import_exports()

        answer = self.dashboard.ask("Give me how I can learn AI agents.")
        self.assertEqual(answer["search"]["topic"], "AI agents")
        self.assertTrue(answer["search"]["learning"])
        self.assertEqual(answer["total"], 2)
        self.assertEqual([row["reel_id"] for row in answer["items"]], ["SampleA", "SampleC"])
        self.assertIn("tutorial", answer["items"][0]["match_reason"])
        page = self.dashboard.posts(**answer["filters"], offset=1, limit=1)
        self.assertEqual(page["items"][0]["reel_id"], "SampleC")

        related = self.dashboard.ask("Can you suggest reels about AI agents and quantum computing?")
        self.assertTrue(related["search"]["related"])
        self.assertEqual(related["title"], "Related results")

    def test_roadmap_reuses_the_previous_search_and_collection_filter(self):
        path = self.dashboard.raw / "saved_posts.json"
        posts = json.loads(path.read_text())
        for shortcode, caption in [
            ("SampleC", "Build an AI agent in a hands-on walkthrough."),
            ("SampleD", "Connect AI agents to workflows with tool calling."),
            ("SampleE", "Testing AI agents and monitoring production failures."),
        ]:
            posts.append({"label_values": [
                {"label": "URL", "href": f"https://www.instagram.com/reel/{shortcode}/"},
                {"label": "Caption", "value": caption},
            ]})
        path.write_text(json.dumps(posts))
        self.dashboard.import_exports()
        collection = self.catalog.create_collection("Learning Lab")["collection"]["collection_id"]
        for shortcode in ("SampleA", "SampleC", "SampleD"):
            self.catalog.change_membership(collection, shortcode, add=True)

        result = self.dashboard.ask("Find reels about AI agents in collection Learning Lab")
        roadmap = self.dashboard.ask(
            "Based on the reels you retrieved give the optimal roadmap to learn AI agents",
            context=result["filters"],
        )
        self.assertEqual(roadmap["kind"], "roadmap")
        self.assertEqual(roadmap["filters"], result["filters"])
        self.assertEqual([step["title"] for step in roadmap["steps"]], [
            "Understand the basics", "Build one small example", "Add a workflow or integration",
        ])
        sources = {step["source"]["url"] for step in roadmap["steps"]}
        self.assertEqual(sources, {item["url"] for item in result["items"]})
        self.assertEqual(self.dashboard.ask("What should I learn first?")["kind"], "message")
        standalone = self.dashboard.ask("Give me a roadmap to learn AI agents")
        self.assertEqual(len(standalone["steps"]), 4)

    def test_analyze_pipeline_runs_in_background_and_updates_evidence(self):
        self.assertIsNone(self.dashboard.start_analysis("UnknownReel"))
        self.assertEqual(self.dashboard.analysis_status("SampleA")["status"], "idle")

        entered = threading.Event()
        release = threading.Event()

        def fake_extract_one(catalog, post, *, evidence_dir, transcriber, cookies=None, on_stage=None, **_kwargs):
            on_stage("downloading", "Downloading reel video…")
            entered.set()
            release.wait(timeout=2)
            on_stage("transcribing", "Transcribing speech audio…")
            segments = [{"start_s": 0.0, "end_s": 2.5, "text": "Agents call tools in a loop."}]
            write_evidence_report(
                evidence_dir, post["reel_id"], post["url"],
                speech_status="complete", segments=segments,
                ocr_status="complete", ocr_text="Agent loop",
                duration_s=10.0, frame_count=1,
            )
            catalog.save_knowledge(
                post["reel_id"], status="completed",
                transcript_text="Agents call tools in a loop.",
                ocr_text="Agent loop", segments=segments,
                frame_count=1, duration_s=10.0,
            )
            return {"reel_id": post["reel_id"], "status": "completed"}

        with patch("src.dashboard.extract_one", side_effect=fake_extract_one) as mock_extract:
            started = self.dashboard.start_analysis("SampleA")
            self.assertEqual(started["status"], "running")
            self.assertTrue(entered.wait(timeout=2))

            duplicate = self.dashboard.start_analysis("SampleA")
            self.assertEqual(duplicate["status"], "running")
            self.assertEqual(duplicate["stage"], "downloading")

            release.set()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                status = self.dashboard.analysis_status("SampleA")
                if status["status"] != "running":
                    break
                time.sleep(0.02)

            self.assertEqual(status["status"], "completed")
            self.assertEqual(self.dashboard.evidence.report("SampleA")["state"], "ready")
            self.assertEqual(mock_extract.call_count, 1)

            already_ready = self.dashboard.start_analysis("SampleA")
            self.assertEqual(already_ready["status"], "completed")
            self.assertEqual(mock_extract.call_count, 1)

    def test_analyze_endpoints_and_failure_reporting(self):
        def failing_extract(*_args, **_kwargs):
            raise MediaError("Instagram requires sign-in for this reel. Pass --cookies.")

        handler_cls = make_handler(self.dashboard)

        def call_handler(method, path, body=None):
            raw_body = json.dumps(body).encode() if body is not None else b""
            headers = {"Host": "127.0.0.1:8765"}
            if body is not None:
                headers["Content-Type"] = "application/json"
                headers["Content-Length"] = str(len(raw_body))
            header_text = "".join(f"{k}: {v}\r\n" for k, v in headers.items())

            handler = handler_cls.__new__(handler_cls)
            handler.server = SimpleNamespace(server_port=8765)
            handler.client_address = ("127.0.0.1", 12345)
            handler.request_version = "HTTP/1.1"
            handler.command = method
            handler.path = path
            handler.requestline = f"{method} {path} HTTP/1.1"
            handler.headers = Parser().parsestr(header_text)
            handler.rfile = BytesIO(raw_body)
            handler.wfile = BytesIO()
            handler._headers_buffer = []
            if method == "POST":
                handler.do_POST()
            else:
                handler.do_GET()
            raw_response = handler.wfile.getvalue()
            head, _, payload = raw_response.partition(b"\r\n\r\n")
            status_code = int(head.splitlines()[0].split()[1])
            return status_code, json.loads(payload)

        with patch("src.dashboard.extract_one", side_effect=failing_extract):
            code, payload = call_handler("POST", "/api/analyze", {"reel_id": "SampleA"})
            self.assertEqual(code, 202)
            self.assertEqual(payload["status"], "running")

            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                code, status = call_handler("GET", "/api/analyze?reel_id=SampleA")
                self.assertEqual(code, 200)
                if status["status"] != "running":
                    break
                time.sleep(0.02)

            self.assertEqual(status["status"], "failed")
            self.assertIn("Instagram requires sign-in", status["error"])

            code, evidence = call_handler("GET", "/api/evidence?reel_id=SampleA")
            self.assertEqual(code, 200)
            self.assertEqual(evidence["state"], "needed")
            self.assertEqual(evidence["analysis"]["status"], "failed")

    def test_fix_mojibake_cleans_instagram_utf8_artifacts(self):
        self.assertEqual(fix_mojibake("Iâ€™ve found"), "I’ve found")
        self.assertEqual(fix_mojibake("Comment â€œdesignâ€\x9d"), "Comment “design”")
        self.assertEqual(fix_mojibake("Normal ASCII text"), "Normal ASCII text")

    def test_matches_deduplicates_reels_with_matching_frames(self):
        extra = Path(self.dashboard.raw) / "saved_posts.json"
        existing = json.loads(extra.read_text(encoding="utf-8"))
        existing.append({"timestamp": 1700200000, "label_values": [
            {"label": "URL", "href": "https://www.instagram.com/reel/SampleDup/"},
            {"label": "Caption", "value": "Different caption about AI agents and retrieval."},
        ]})
        extra.write_text(json.dumps(existing), encoding="utf-8")
        self.dashboard.import_exports()
        with patch.object(
            self.dashboard.evidence,
            "frame_fingerprint",
            side_effect=lambda rid: {
                "SampleDup": ("dhash", 0b10101010),
                "SampleA": ("dhash", 0b10101011),  # 1-bit difference -> visual duplicate
            }.get(rid),
        ):
            result = self.dashboard.matches(query="AI")
        ids = [item["reel_id"] for item in result["items"]]
        self.assertEqual(ids, ["SampleDup"])
        self.assertEqual(result["total"], 1)
