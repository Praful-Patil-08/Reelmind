import json
from zipfile import ZipFile

import httpx

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from src.batch_benchmark import measure_pack, seed_batch
from src.catalog import CatalogError, local_catalog
from src.context_pack import evidence_pack, size_bytes
from src.dashboard import Dashboard
from src.evidence_transfer import export_text, import_text
from src.plugin_package import build
from src.plugin_upload import UploadError
from src.extractor import WhisperTranscriber, extract_one, ocr_frames
from src.jobs import Jobs, worker_count
from src.mcp_server import RequestBudget, ToolError
from src.study_context import EvidenceLibrary


class BatchTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = local_catalog(self.root / "db")
        self.ids = seed_batch(self.catalog)

    def test_63_snapshot_pause_resume_priority(self):
        with patch("src.dashboard.ThreadPoolExecutor"):
            dash = Dashboard(self.catalog, self.root)
        page = dash.ask("AI agents")
        self.assertEqual(len(page["items"]), 63)
        self.assertEqual(dash.analyze_batch(self.ids)["pending"], 0)
        self.assertEqual(dash.analyze_batch(self.ids, start=True)["pending"], 63)
        self.assertEqual(dash.analyze_batch(self.ids, action="pause")["paused"], 63)
        recorded = []
        queue = Jobs(self.catalog, Mock(), lambda rid, callback: recorded.append(rid))
        queue.drain()
        self.assertEqual(recorded, [])
        queue.control(self.ids, "resume")
        queue.control([self.ids[-1]], "prioritize")
        with patch.dict("os.environ", REELMIND_WORKERS="1"):
            queue.drain()
        self.assertEqual(recorded[0], self.ids[-1])
        self.assertEqual(sorted(recorded), sorted(self.ids))

    def test_questions_do_not_start_analysis(self):
        with patch("src.dashboard.ThreadPoolExecutor"), patch("src.dashboard.gemini_api_key", return_value=""):
            dashboard = Dashboard(self.catalog, self.root)
            request = {"scope": "observatory", "reel_ids": self.ids, "curated": True}
            for question in ("How do I analyze all reels?", "Do not analyze these reels", "Show AI agents"):
                result = dashboard.agent_ask({**request, "prompt": question})
                self.assertEqual(result["mode"], "fallback")
            self.assertEqual(result["result"]["items"][0]["kind"], "Caption")
            self.assertEqual(dashboard.analyze_batch(self.ids)["pending"], 0)
            started = dashboard.agent_ask({**request, "prompt": "Analyze all"})
            self.assertEqual(started["pending"], 63)

    def test_local_folder_never_falls_back_to_download(self):
        with patch.dict("os.environ", REELMIND_MEDIA_DIR=str(self.root)), \
             patch("src.extractor.download_reel_mp4") as download:
            dashboard = Dashboard(self.catalog, self.root)
            self.addCleanup(dashboard._analysis_pool.shutdown)
            with self.assertRaises(FileNotFoundError):
                dashboard._extract(self.ids[0], None)
            download.assert_not_called()

    def test_pack_budget_duplicates_missing_and_scope(self):
        report = measure_pack(self.catalog, self.ids)
        self.assertEqual(report["reviewed"], 63)
        self.assertLess(report["compact_bytes"], report["full_bytes"])
        pack = evidence_pack(self.catalog, "AI agents", self.ids, max_bytes=1024)
        self.assertLessEqual(size_bytes(pack), 1024)
        texts = [item["text"] for item in pack["items"]]
        self.assertTrue(texts)
        self.assertEqual(len(texts), len(set(texts)))
        self.assertTrue(any(item["at_s"] == 4 for item in pack["items"]))
        self.assertFalse(evidence_pack(self.catalog, "gardening", self.ids)["items"])
        with self.assertRaises(CatalogError):
            evidence_pack(self.catalog, "agents", ["Unknown"])

    def test_duplicate_local_media_one_inference(self):
        video = self.root / "local.mp4"
        video.write_bytes(b"synthetic")
        worker = WhisperTranscriber()
        worker.transcribe = Mock(return_value=("complete", [{"text": "AI agents", "start_s": 1, "end_s": 2}]))
        directory = self.root / "reports"

        def frames(source, folder, **kwargs):
            path = folder / "image.jpg"
            path.write_bytes(b"image")
            return [path]

        def analyze(rid):
            return extract_one(self.catalog, self.catalog.get(rid), evidence_dir=directory,
                               transcriber=worker, local_file=video)

        with patch("src.extractor.probe_video", return_value={"has_audio": True, "duration_s": 5}), \
             patch("src.extractor.extract_keyframes", side_effect=frames), \
             patch("src.extractor.ocr_frames", return_value=("complete", "Example text")), \
             patch("src.extractor.download_reel_mp4") as download, ThreadPoolExecutor(2) as pool:
            results = list(pool.map(analyze, self.ids[:2]))
            self.assertEqual(sum(row["reused"] for row in results), 1)
            worker.transcribe.assert_called_once()
            for rid in self.ids[:2]:
                self.assertTrue(EvidenceLibrary(directory).ready(rid))
            video.write_bytes(b"changed")
            self.assertFalse(analyze(self.ids[2])["reused"])
            download.assert_not_called()

    def test_resource_caps_and_ocr(self):
        with patch.dict("os.environ", REELMIND_WORKERS="63"):
            self.assertLessEqual(worker_count(), 2)
        path = self.root / "sample"
        path.write_bytes(b"same frame")
        with patch("src.extractor.shutil.which", return_value="mock"), \
             patch("src.extractor._ocr_single_frame", return_value=["Hello world"]) as recognize:
            self.assertEqual(ocr_frames([path, path]), ("complete", "Hello world"))
            recognize.assert_called_once()
            recognize.return_value = None
            self.assertEqual(ocr_frames([path])[0], "unavailable")

    def test_budget_is_account_scoped(self):
        budget = RequestBudget()
        for _ in range(4):
            budget.check("one", importing=True)
        with self.assertRaises(ToolError):
            budget.check("one", importing=True)
        budget.check("two", importing=True)
        budget.check("one")

    def test_transfer_is_scoped_and_atomic(self):
        measure_pack(self.catalog, self.ids[:2])
        path = self.root / "transfer.json"
        export_text(self.catalog, self.ids[:2], path)
        target = local_catalog(self.root / "other")
        seed_batch(target, 1)
        attachment = {"download_url": "https://files.example.test/test"}

        def load():
            transport = httpx.MockTransport(lambda _: httpx.Response(200, content=path.read_bytes()))
            return import_text(target, attachment, {"files.example.test"}, transport=transport)

        with self.assertRaises(CatalogError):
            load()
        self.assertEqual(target.get_knowledge(self.ids[:1])[0]["knowledge"]["status"], "pending")
        seed_batch(target, 2)
        self.assertEqual(load()["added"], 2)
        self.assertEqual(load()["skipped"], 2)
        self.assertTrue(evidence_pack(target, "citations")["items"])
        bad = json.loads(path.read_bytes())
        bad["items"][0]["segments"][0]["start_s"] = -1
        path.write_text(json.dumps(bad))
        with self.assertRaises(UploadError):
            load()

    def test_zip_has_only_public_manifests(self):
        path = self.root / "draft.zip"
        site = "https://example.test"
        args = (path, site, site+"/authorize", site+"/token", site+"/register", "Example")
        with self.assertRaises(ValueError):
            build(*args)
        build(*args, draft=True)
        with ZipFile(path) as archive:
            self.assertEqual(archive.namelist(), ["plugin.json", "mcp.json"])
            review = json.loads(archive.read("plugin.json"))["extensions"]["com.openai"]["review"]
            self.assertEqual([len(review["test_cases"][key]) for key in ("positive", "negative")], [5, 3])
            self.assertEqual(json.loads(archive.read("mcp.json"))["mcpServers"]["reelmind"]["url"], site+"/mcp")
