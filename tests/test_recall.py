import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from src import embeddings
from src.agent import AgentError, run_agent
from src.catalog import Catalog, CatalogError, local_catalog
from src.dashboard import Dashboard
from src.jobs import Jobs
from src.recall import feedback, recall, search
from src.sample_library import seed
from src.study_context import EvidenceLibrary


class RecallTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.catalog = local_catalog(self.root)
        seed(self.catalog)
        env = patch.dict(os.environ, {"REELMIND_ENCODER": "", "GEMINI_API_KEY": ""})
        env.start()
        self.addCleanup(env.stop)

    def test_incomplete_memory_and_dates(self):
        page = recall(self.catalog, "woh tez aur dheere wala pointer")
        floyd = next(item for item in page["items"] if item["reel_id"] == "Floyd")
        self.assertTrue(floyd["evidence"])
        self.assertEqual(recall(self.catalog, "Floyd", saved_before="2020-01-01")["items"], [])
        self.assertEqual(recall(self.catalog, "quantum entanglement")["status"], "insufficient")
        self.assertEqual(recall(self.catalog, "tokens at a fixed rate")["items"][0]["evidence"][0]["at_s"], 16)

    def test_feedback_cannot_escape_filters_or_accounts(self):
        query = "my private association"
        self.assertFalse(search(self.catalog, query)["items"])
        self.assertTrue(search(self.catalog, query)["search"]["cache_hit"])
        feedback(self.catalog, query, "Floyd", 1)
        self.assertEqual(search(self.catalog, query)["items"][0]["reel_id"], "Floyd")
        self.assertFalse(search(self.catalog, query, collection_id=999)["items"])
        other = Catalog(self.root, "issuer", "other")
        seed(other)
        self.assertFalse(search(other, query)["items"])
        feedback(self.catalog, query, "Floyd", 0)
        self.assertFalse(search(self.catalog, query)["items"])
        with self.assertRaises(CatalogError):
            feedback(self.catalog, query, "Floyd", True)

    def test_reindex_invalidates_and_pagination_is_stable(self):
        first = search(self.catalog, "redis", limit=1)
        next_page = search(self.catalog, "redis", offset=first["next_offset"], limit=1)
        self.assertNotEqual(first["items"][0]["reel_id"], next_page["items"][0]["reel_id"])
        self.assertFalse(search(self.catalog, "satellite")["items"])
        self.catalog.save_knowledge("Data", status="completed", transcript_text="Satellite launch")
        self.assertEqual(search(self.catalog, "satellite")["items"][0]["reel_id"], "Data")

    def test_old_catalog_backfill(self):
        with self.catalog.connect() as db, db:
            for name in ("recall_index_state", "recall_vectors", "recall_feedback", "recall_version", "recall_concepts"):
                db.execute("DROP TABLE " + name)
        self.assertEqual(search(self.catalog, "nearby drivers")["items"][0]["reel_id"], "Geo")

    def test_grounded_agent_accepts_only_actual_quotes(self):
        def respond(payload, **kwargs):
            context = payload["contents"][-1]["parts"][0]["text"]
            raw = context.split("Preloaded context: ")[1].split("]\n\nUser question")[0]
            source = json.loads(raw)["preloaded_reel_knowledge"]["items"][0]["evidence"][0]
            claim = {"text": "Spending tokens limits requests.", "id": source["id"], "quote": source["text"]}
            claim.update(overrides)
            return {"candidates": [{"content": {"parts": [{"text": json.dumps({"claims": [claim]})}]}}]}

        for overrides in ({}, {"id": "invented"}, {"quote": "An invented sentence."}):
            result = run_agent(self.catalog, EvidenceLibrary(self.root), prompt="token refill",
                               scope="observatory", reel_ids=["Bucket"], caller=respond, grounded=True, api_key="fake")
            self.assertEqual(result["status"], "insufficient" if overrides else "cited")
            if not overrides:
                self.assertEqual(result["claims"][0]["source"]["at_s"], 16)
            else:
                self.assertFalse(result["sources"])

    def test_agent_failure_and_tool_budget(self):
        calls = [{"functionCall": {"name": "list_collections", "args": {}}}] * 9
        with self.assertRaises(AgentError):
            run_agent(self.catalog, EvidenceLibrary(self.root), prompt="x", api_key="fake", grounded=True,
                      caller=lambda *args, **kwargs: {"candidates": [{"content": {"parts": calls}}]})
        dashboard = Dashboard(self.catalog, self.root)
        self.addCleanup(dashboard._analysis_pool.shutdown)
        with patch("src.dashboard.gemini_api_key", return_value="fake"), patch(
                "src.dashboard.run_agent", side_effect=AgentError("unavailable")):
            result = dashboard.agent_ask({"prompt": "tortoise and hare"})
        self.assertTrue(result["model_unavailable"])
        self.assertTrue(result["result"]["items"])

    def test_resume_interrupted_job_and_retry(self):
        queue = Jobs(self.catalog, Mock(), Mock())
        queue.enqueue("Floyd")
        queue.stage("Floyd", "processing", "Processing")
        extract = Mock(side_effect=[TimeoutError(), None])
        with patch("src.jobs.time.sleep"), ThreadPoolExecutor(max_workers=1) as pool:
            resumed = Jobs(self.catalog, pool, extract)
        self.assertEqual(extract.call_count, 2)
        self.assertEqual(resumed.status("Floyd")["status"], "completed")

    def test_optional_encoder(self):
        path = Path(".venv/reelmind-encoder")
        if not (path / "onnx/model_quantized.onnx").exists():
            self.skipTest("Local encoder unavailable")
        with patch.dict(os.environ, REELMIND_ENCODER=str(path)):
            result = search(self.catalog, "linked list")
            self.assertIn("multilingual", result["search"]["semantic"])
            with self.catalog.connect() as db:
                self.assertGreater(db.execute("SELECT count(*) FROM recall_vectors").fetchone()[0], 0)
            self.catalog.save_knowledge("Graph", status="completed", transcript_text="Changed")
            with patch("src.embeddings.encode", wraps=embeddings.encode) as encode:
                search(self.catalog, "linked list")
                self.assertEqual(len(encode.call_args.args[1]), 1)


class ShowcaseTests(unittest.TestCase):
    def test_synthetic_only_and_limits(self):
        from starlette.testclient import TestClient
        from src.showcase import app

        with TestClient(app) as client:
            self.assertTrue(client.get("/healthz").json()["demo"])
            for path in ("/", "/assets/recall.js", "/assets/recall.css", "/assets/study-common.js"):
                self.assertEqual(client.get(path).status_code, 200)
            for path in ("/api/analyze", "/api/import", "/api/feedback", "/api/agent"):
                self.assertEqual(client.post(path, json={}).status_code, 404)
            self.assertEqual(client.post("/api/recall", content=b"x"*5000).status_code, 413)
            self.assertEqual(client.post("/api/recall", json={"query": 123}).status_code, 400)
            result = client.post("/api/recall", json={"query": "paas wali cab"}).json()
            self.assertEqual(result["items"][0]["reel_id"], "Geo")
            self.assertNotIn("url", result["items"][0])
            for _ in range(21):
                response = client.post("/api/recall", json={})
            self.assertEqual(response.status_code, 429)
