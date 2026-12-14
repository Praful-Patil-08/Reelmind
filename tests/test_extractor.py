"""Tests for SQLite knowledge indexing and the one-pass reel extractor."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from src.catalog import Catalog, local_catalog
from src.extractor import WhisperTranscriber, _decode_audio_ffmpeg, extract_batch, extract_one
from src.media import MediaError
from src.study_context import EvidenceLibrary


def sample_manifest():
    return {
        "summary": {
            "files_scanned": 1,
            "saved_posts_rows": 2,
            "collection_rows": 1,
            "unique_posts": 2,
            "duplicate_links": 0,
            "invalid_links": 0,
            "routes": {"reel": 2},
        },
        "collections": [{"id": "c1", "name": "AI", "source_timestamp": 1700000000}],
        "posts": [
            {
                "shortcode": "REEL1",
                "url": "https://www.instagram.com/reel/REEL1/",
                "saved_timestamp": 1700000100,
                "collection_ids": ["c1"],
                "caption": "Intro caption",
            },
            {
                "shortcode": "REEL2",
                "url": "https://www.instagram.com/reel/REEL2/",
                "saved_timestamp": 1700000200,
                "collection_ids": ["c1"],
                "caption": "Second caption",
            },
        ],
    }


class StubTranscriber:
    def transcribe(self, _audio_path):
        return "complete", [{"start_s": 0.0, "end_s": 4.2, "text": "Use langgraph for multi agent workflows"}]


class ExtractorTests(unittest.TestCase):
    def test_knowledge_indexing_and_search(self):
        with TemporaryDirectory() as tmp:
            catalog = Catalog(Path(tmp) / "db", "local", "test")
            catalog.import_manifest(sample_manifest())

            pending = catalog.list_pending_reels(limit=10)
            self.assertEqual([item["reel_id"] for item in pending], ["REEL2", "REEL1"])

            catalog.save_knowledge(
                "REEL1",
                status="completed",
                transcript_text="Use langgraph for multi agent workflows",
                ocr_text="pip install langgraph",
                segments=[{"start_s": 0.0, "end_s": 4.2, "text": "Use langgraph for multi agent workflows"}],
                frame_count=2,
                duration_s=15.0,
            )

            found = catalog.find(query="langgraph")
            self.assertEqual([item["reel_id"] for item in found["items"]], ["REEL1"])

            knowledge = catalog.get_knowledge(["REEL1"])
            self.assertEqual(len(knowledge), 1)
            self.assertEqual(knowledge[0]["knowledge"]["status"], "completed")
            self.assertEqual(knowledge[0]["knowledge"]["ocr_text"], "pip install langgraph")
            self.assertEqual(len(knowledge[0]["knowledge"]["segments"]), 1)

            pending_after = catalog.list_pending_reels(limit=10)
            self.assertEqual([item["reel_id"] for item in pending_after], ["REEL2"])

    def test_extract_batch_writes_evidence_and_handles_failures(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = Catalog(root / "db", "local", "test")
            catalog.import_manifest(sample_manifest())
            evidence_dir = root / "evidence"
            posts = catalog.list_pending_reels(limit=10)

            def fake_download(url, destination, cookies=None):
                if "REEL2" in url:
                    raise MediaError("Simulated download failure")
                destination.write_bytes(b"fake-mp4")
                return {"duration_s": 12.0, "has_audio": True}

            def fake_frames(_mp4, out_dir, *, duration_s, max_frames=6):
                out_dir.mkdir(parents=True, exist_ok=True)
                frame = out_dir / "keyframe_01.jpg"
                frame.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 16)
                (out_dir / "frame.jpg").write_bytes(frame.read_bytes())
                return [frame]

            with (
                patch("src.extractor.download_reel_mp4", side_effect=fake_download),
                patch("src.extractor.extract_keyframes", side_effect=fake_frames),
                patch("src.extractor.ocr_frames", return_value=("complete", "Slide title")),
                patch("src.extractor.WhisperTranscriber", return_value=StubTranscriber()),
            ):
                results = extract_batch(catalog, posts, evidence_dir=evidence_dir, delay_s=0)

            by_id = {item["reel_id"]: item for item in results}
            self.assertEqual(by_id["REEL2"]["status"], "failed")
            self.assertEqual(by_id["REEL1"]["status"], "completed")

            report = EvidenceLibrary(evidence_dir).report("REEL1")
            self.assertEqual(report["state"], "ready")
            self.assertEqual(report["ocr"], "Slide title")
            self.assertEqual(len(report["segments"]), 1)

    def test_decode_audio_ffmpeg_returns_normalized_float32(self):
        pcm = np.array([0, 16384, -32768], dtype=np.int16).tobytes()
        completed = subprocess.CompletedProcess(args=["ffmpeg"], returncode=0, stdout=pcm, stderr=b"")
        with patch("src.extractor.subprocess.run", return_value=completed) as run_mock:
            audio = _decode_audio_ffmpeg(Path("sample.m4a"), sampling_rate=16000)

        self.assertEqual(audio.dtype, np.float32)
        np.testing.assert_allclose(audio, np.array([0.0, 0.5, -1.0], dtype=np.float32))
        cmd = run_mock.call_args.args[0]
        self.assertIn("s16le", cmd)
        self.assertIn("16000", cmd)

    def test_decode_audio_ffmpeg_raises_media_error_on_failure(self):
        failed = subprocess.CompletedProcess(args=["ffmpeg"], returncode=1, stdout=b"", stderr=b"bad input")
        with patch("src.extractor.subprocess.run", return_value=failed):
            with self.assertRaises(MediaError):
                _decode_audio_ffmpeg(Path("broken.m4a"))

    def test_whisper_transcriber_passes_numpy_array_to_model(self):
        captured = {}

        class FakeModel:
            feature_extractor = SimpleNamespace(sampling_rate=16000)

            def transcribe(self, audio, vad_filter=True, language=None, initial_prompt=None):
                captured["audio"] = audio
                captured["vad_filter"] = vad_filter
                captured["language"] = language
                return [SimpleNamespace(start=0.0, end=1.25, text=" Hello world ")], None

        transcriber = WhisperTranscriber("base")
        transcriber._model = FakeModel()
        transcriber._available = True

        samples = np.array([0.0, 0.25, -0.25], dtype=np.float32)
        with patch("src.extractor._decode_audio_ffmpeg", return_value=samples):
            status, segments = transcriber.transcribe(Path("clip.m4a"))

        self.assertEqual(status, "complete")
        self.assertIsInstance(captured["audio"], np.ndarray)
        self.assertEqual(captured["audio"].dtype, np.float32)
        self.assertTrue(captured["vad_filter"])
        self.assertEqual(segments, [{"start_s": 0.0, "end_s": 1.25, "text": "Hello world"}])

    def test_whisper_transcriber_handles_empty_audio(self):
        transcriber = WhisperTranscriber("base")
        transcriber._model = SimpleNamespace(feature_extractor=SimpleNamespace(sampling_rate=16000))
        transcriber._available = True

        with patch("src.extractor._decode_audio_ffmpeg", return_value=np.array([], dtype=np.float32)):
            status, segments = transcriber.transcribe(Path("empty.m4a"))

        self.assertEqual(status, "no_audio")
        self.assertEqual(segments, [])

    def test_extract_one_falls_back_to_thumbnail_for_photo_posts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = local_catalog(root / "index")
            catalog.import_manifest(sample_manifest())
            post = catalog.browse()["items"][0]
            evidence_dir = root / "evidence"

            def fake_thumb(_url, dest, cookies=None):
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 32)
                return True

            with (
                patch("src.extractor.download_reel_mp4", side_effect=MediaError("Instagram did not expose a downloadable video for this post.")),
                patch("src.extractor.download_post_thumbnail", side_effect=fake_thumb),
                patch("src.extractor.ocr_frames", return_value=("complete", "Load balancer diagram")),
            ):
                result = extract_one(
                    catalog,
                    post,
                    evidence_dir=evidence_dir,
                    transcriber=SimpleNamespace(transcribe=lambda _p: ("no_audio", [])),
                )

            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["speech_status"], "no_audio")
            self.assertEqual(result["frames"], 1)
            self.assertTrue((evidence_dir / post["reel_id"] / "frame.jpg").is_file())
            self.assertEqual(catalog.get_knowledge([post["reel_id"]])[0]["knowledge"]["ocr_text"], "Load balancer diagram")


if __name__ == "__main__":
    unittest.main()
