"""Tests for the Gemini tool-calling agent and Dashboard /api/agent fallback."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from src.agent import AgentError, _call_gemini, build_system_instruction, filter_relevant_reels, load_blueprint, run_agent
from src.catalog import local_catalog
from src.dashboard import Dashboard
from src.extractor import write_evidence_report
from src.study_context import EvidenceLibrary


class AgentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.raw = root / "raw"
        self.raw.mkdir()
        (self.raw / "saved_posts.json").write_text(json.dumps([
            {"timestamp": 1700000000, "label_values": [
                {"label": "URL", "href": "https://www.instagram.com/reel/ReelOne/"},
                {"label": "Caption", "value": "How AI agents use tool calling in a loop."},
            ]},
            {"timestamp": 1700100000, "label_values": [
                {"label": "URL", "href": "https://www.instagram.com/reel/ReelTwo/"},
                {"label": "Caption", "value": "Unanalyzed reel on vector memory."},
            ]},
        ]), encoding="utf-8")

        self.catalog = local_catalog(root / "index")
        self.dashboard = Dashboard(self.catalog, self.raw)
        self.addCleanup(self.dashboard._analysis_pool.shutdown, wait=True)
        self.dashboard.import_exports()
        self.evidence = EvidenceLibrary(self.dashboard.evidence.root)

        write_evidence_report(
            self.evidence.root,
            "ReelOne",
            "https://www.instagram.com/reel/ReelOne/",
            speech_status="complete",
            segments=[{"start_s": 1.0, "end_s": 4.0, "text": "Always bound your agent loop with max_steps."}],
            ocr_status="complete",
            ocr_text="max_steps = 5",
            duration_s=12.0,
            frame_count=1,
        )

    def test_run_agent_executes_multi_step_tool_calls_and_tracks_provenance(self):
        calls = []

        def fake_caller(payload, *, api_key, model):
            calls.append(json.loads(json.dumps(payload)))
            if len(calls) == 1:
                return {
                    "candidates": [{
                        "content": {
                            "parts": [{"functionCall": {"name": "search_reels", "args": {"query": "AI agents"}}}]
                        }
                    }]
                }
            if len(calls) == 2:
                return {
                    "candidates": [{
                        "content": {
                            "parts": [{"functionCall": {
                                "name": "get_reel_knowledge",
                                "args": {"reel_ids": ["ReelOne", "ReelTwo"]},
                            }}]
                        }
                    }]
                }
            return {
                "candidates": [{
                    "content": {
                        "parts": [{"text": "ReelOne explains bounding the agent loop with max_steps (0:01). ReelTwo still needs analysis."}]
                    }
                }]
            }

        result = run_agent(
            self.catalog,
            self.evidence,
            prompt="What do my AI agent reels say?",
            scope="observatory",
            reel_ids=["ReelOne", "ReelTwo"],
            history=[{"q": "Earlier question", "a": "Earlier answer"}],
            api_key="test-key",
            caller=fake_caller,
        )

        self.assertEqual(result["mode"], "agent")
        self.assertEqual(result["tools_used"], ["search_reels", "get_reel_knowledge"])
        self.assertEqual({s["reel_id"] for s in result["sources"]}, {"ReelOne", "ReelTwo"})
        self.assertEqual(result["missing"], ["ReelTwo"])
        self.assertNotIn("ReelOne", result["answer"])
        self.assertNotIn("ReelTwo", result["answer"])
        self.assertIn("max_steps", result["answer"])
        # History + current question + 2*(model call + user functionResponse)
        self.assertEqual(len(calls[0]["contents"]), 3)
        self.assertEqual(calls[2]["contents"][-1]["parts"][0]["functionResponse"]["name"], "get_reel_knowledge")

    def test_run_agent_enforces_max_steps_and_missing_key(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(AgentError):
                run_agent(self.catalog, self.evidence, prompt="Hello")

        def endless_tool_caller(*_args, **_kwargs):
            return {
                "candidates": [{
                    "content": {"parts": [{"functionCall": {"name": "list_collections", "args": {}}}]}
                }]
            }

        with self.assertRaises(AgentError):
            run_agent(
                self.catalog,
                self.evidence,
                prompt="Loop forever",
                api_key="test-key",
                max_steps=2,
                caller=endless_tool_caller,
            )

    def test_dashboard_agent_ask_falls_back_without_api_key_and_uses_agent_with_key(self):
        with patch.dict(os.environ, {}, clear=True), patch("src.agent._read_dotenv_key", return_value=""):
            fallback = self.dashboard.agent_ask({
                "scope": "observatory",
                "prompt": "What does it say about max_steps?",
                "reel_ids": ["ReelOne"],
            })
        self.assertEqual(fallback["mode"], "fallback")
        self.assertIn("max_steps", fallback["result"]["items"][0]["text"])

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch("src.dashboard.run_agent", return_value={
                "mode": "agent", "model": "gemini-3.5-flash-lite", "answer": "Synthesized answer.",
                "sources": [], "missing": [], "tools_used": ["get_reel_knowledge"],
            }) as mocked:
                agent_res = self.dashboard.agent_ask({
                    "scope": "observatory",
                    "prompt": "Summarize this reel",
                    "reel_ids": ["ReelOne"],
                })
        self.assertEqual(agent_res["mode"], "agent")
        self.assertEqual(agent_res["answer"], "Synthesized answer.")
        self.assertEqual(mocked.call_count, 1)

    def test_hosted_dashboard_uses_gemini_when_api_key_is_set(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            hosted_dash = Dashboard(self.catalog, self.raw, uploaded_media_dir=Path(tmp) / "clips")
            self.addCleanup(hosted_dash._analysis_pool.shutdown, wait=True)
            with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                with patch("src.dashboard.run_agent", return_value={
                    "mode": "agent", "model": "gemini-3.5-flash-lite", "answer": "Hosted Gemini answer.",
                    "sources": [], "missing": [], "tools_used": [],
                }) as mocked:
                    res = hosted_dash.agent_ask({
                        "scope": "observatory",
                        "prompt": "What is going on?",
                        "reel_ids": ["ReelOne"],
                    })
        self.assertEqual(res["mode"], "agent")
        self.assertEqual(res["answer"], "Hosted Gemini answer.")
        self.assertEqual(mocked.call_count, 1)

    def test_call_gemini_passes_ssl_context_and_surfaces_url_reason(self):
        with patch("src.agent.urlopen", side_effect=URLError("CERTIFICATE_VERIFY_FAILED")) as mock_open:
            with self.assertRaises(AgentError) as ctx:
                _call_gemini({"contents": []}, api_key="test-key")
        self.assertIn("CERTIFICATE_VERIFY_FAILED", str(ctx.exception))
        self.assertIn("context", mock_open.call_args.kwargs)

    def test_run_agent_preloads_observatory_context_for_single_call_answer(self):
        calls = []

        def one_shot_caller(payload, *, api_key, model):
            calls.append(payload)
            return {
                "candidates": [{
                    "content": {"parts": [{"text": "Bound your loop with max_steps (ReelOne)."}]}
                }]
            }

        result = run_agent(
            self.catalog,
            self.evidence,
            prompt="What does this reel say?",
            scope="observatory",
            reel_ids=["ReelOne", "ReelTwo"],
            api_key="test-key",
            caller=one_shot_caller,
        )
        self.assertEqual(len(calls), 1)
        prompt_text = calls[0]["contents"][0]["parts"][0]["text"]
        self.assertIn("Always bound your agent loop with max_steps.", prompt_text)
        self.assertEqual(result["tools_used"], [])
        self.assertEqual({s["reel_id"] for s in result["sources"]}, {"ReelOne", "ReelTwo"})
        self.assertEqual(result["missing"], ["ReelTwo"])
        self.assertNotIn("ReelOne", result["answer"])

    def test_guardrails_strip_instagram_urls_shortcodes_paths_and_secrets(self):
        def leaky_caller(*_args, **_kwargs):
            return {
                "candidates": [{
                    "content": {
                        "parts": [{"text": (
                            "Check this reel (https://www.instagram.com/reel/DauGVtstiAe/, shortcode DauGVtstiAe) "
                            "and ReelOne at /Users/praful/Desktop/reelMind/data/private/google_token.json "
                            "with key AIzaSyDummySecretToken1234567890."
                        )}]
                    }
                }]
            }

        result = run_agent(
            self.catalog,
            self.evidence,
            prompt="Summarize this",
            scope="observatory",
            reel_ids=["ReelOne", "DauGVtstiAe"],
            api_key="test-key",
            caller=leaky_caller,
        )
        ans = result["answer"]
        self.assertNotIn("instagram.com", ans)
        self.assertNotIn("DauGVtstiAe", ans)
        self.assertNotIn("ReelOne", ans)
        self.assertNotIn("/Users/praful", ans)
        self.assertNotIn("AIzaSyDummy", ans)
        self.assertIn("[local-path]", ans)
        self.assertIn("[redacted]", ans)

    def test_guardrails_replace_technical_jargon_for_layman_readers(self):
        def jargon_caller(*_args, **_kwargs):
            return {
                "candidates": [{
                    "content": {
                        "parts": [{"text": (
                            "Not specified in the caption, OCR text, or transcript. "
                            "Check evidence_state and metadata."
                        )}]
                    }
                }]
            }

        result = run_agent(
            self.catalog,
            self.evidence,
            prompt="What song is this?",
            scope="observatory",
            reel_ids=["ReelOne"],
            api_key="test-key",
            caller=jargon_caller,
        )
        ans = result["answer"]
        self.assertNotIn("OCR", ans)
        self.assertNotIn("transcript", ans.lower())
        self.assertNotIn("evidence_state", ans)
        self.assertNotIn("metadata", ans.lower())
        self.assertIn("on-screen text", ans)
        self.assertIn("spoken words", ans)

    def test_blueprint_loads_and_renders_system_instruction(self):
        bp = load_blueprint()
        self.assertEqual(bp["version"], 1)
        self.assertTrue(bp["do_not_show"])
        instruction = build_system_instruction(bp)
        self.assertIn("DO NOT SHOW", instruction)
        self.assertIn("HOW TO RESPOND", instruction)
        self.assertIn("1-3 short sentences", instruction)

    def test_filter_relevant_reels_drops_off_topic_matches_and_fails_open(self):
        items = [
            {"reel_id": "ReelOne", "url": "https://www.instagram.com/reel/ReelOne/",
             "caption": "8 AI engineer skills, like riding a bike.", "collections": ["AI"]},
            {"reel_id": "ReelTwo", "url": "https://www.instagram.com/reel/ReelTwo/",
             "caption": "Best road bikes for city commuting.", "collections": ["Cycling"]},
        ]

        def rerank_caller(*_args, **_kwargs):
            return {"candidates": [{"content": {"parts": [{"text": '{"relevant_ids": ["ReelTwo"]}'}]}}]}

        kept = filter_relevant_reels(
            "bikes", items, self.catalog, self.evidence, api_key="test-key", caller=rerank_caller,
        )
        self.assertEqual([r["reel_id"] for r in kept], ["ReelTwo"])

        def failing_caller(*_args, **_kwargs):
            raise AgentError("network down")

        fallback = filter_relevant_reels(
            "bikes", items, self.catalog, self.evidence, api_key="test-key", caller=failing_caller,
        )
        self.assertEqual([r["reel_id"] for r in fallback], ["ReelOne", "ReelTwo"])

    def test_filter_observatory_reels_tool_returns_curated_reels(self):
        calls = []

        def curate_caller(payload, *, api_key, model):
            calls.append(payload)
            if len(calls) == 1:
                return {
                    "candidates": [{
                        "content": {
                            "parts": [{"functionCall": {
                                "name": "filter_observatory_reels",
                                "args": {"kept_reel_ids": ["ReelTwo"]},
                            }}]
                        }
                    }]
                }
            return {
                "candidates": [{
                    "content": {"parts": [{"text": "Kept only the vector memory reel."}]}
                }]
            }

        result = run_agent(
            self.catalog,
            self.evidence,
            prompt="Keep only vector memory reels and remove the rest.",
            scope="observatory",
            reel_ids=["ReelOne", "ReelTwo"],
            api_key="test-key",
            caller=curate_caller,
        )
        self.assertEqual([r["reel_id"] for r in result["curated_reels"]], ["ReelTwo"])
        self.assertIn("filter_observatory_reels", result["tools_used"])

    def test_dashboard_agent_ask_expands_observatory_filters_beyond_page_one(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch("src.dashboard.run_agent", return_value={
                "mode": "agent", "model": "gemini-3.5-flash-lite", "answer": "Checked all.",
                "sources": [], "missing": [], "tools_used": [],
            }) as mocked:
                self.dashboard.agent_ask({
                    "scope": "observatory",
                    "prompt": "Filter these reels",
                    "reel_ids": ["ReelOne", "ReelTwo"],
                    "filters": {"saved_after": "2023-01-01"},
                })
        passed_ids = mocked.call_args.kwargs["reel_ids"]
        self.assertEqual(set(passed_ids), {"ReelOne", "ReelTwo"})

    def test_dashboard_agent_ask_routes_batch_analyze_order_without_llm(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch("src.dashboard.run_agent") as mocked_agent, \
                 patch.object(self.dashboard, "analyze_batch", return_value={
                     "total": 2, "ready": 1, "pending": 1, "failed": 0,
                 }) as mocked_batch:
                result = self.dashboard.agent_ask({
                    "scope": "observatory",
                    "prompt": "Analyze all the 2 reels in parallel, and then I will query on it.",
                    "reel_ids": ["ReelOne", "ReelTwo"],
                })
        mocked_agent.assert_not_called()
        mocked_batch.assert_called_once_with(["ReelOne", "ReelTwo"], start=True)
        self.assertEqual(result["mode"], "batch_analysis")
        self.assertEqual(result["ready"], 1)
        self.assertEqual(result["pending"], 1)


if __name__ == "__main__":
    unittest.main()
