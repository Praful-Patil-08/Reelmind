import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from src.catalog import local_catalog
from src.dashboard import Dashboard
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
