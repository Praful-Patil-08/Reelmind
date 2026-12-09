"""Read private analysis artifacts and retrieve evidence for scoped inquiries."""

import json
import math
import re
from pathlib import Path

from src.catalog import CatalogError
from src.parser import normalize_url


REEL_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
FRAME_TYPES = {"frame.jpg": "image/jpeg", "frame.png": "image/png", "frame.webp": "image/webp"}
COMMON = set("""
a about all an and answer are as ask based be can cite could compare curate did do explain
extract find for from give have how i in into is it list me my note notes of on or please reels
saved say search show related summarize take tell than that the their them these this those
to turn use was were what when which who will with would you checklist key points highlights
analyze organize group recurring ideas entries up into
""".split())


def terms(text):
    return set(re.findall(r"[^\W_]+", text.casefold())) - COMMON


def report_path(root, reel_id, name):
    if not isinstance(reel_id, str) or not REEL_ID.fullmatch(reel_id):
        raise CatalogError("Choose a saved reel.")
    root = root.resolve()
    folder = root / reel_id
    path = folder / name
    if path.resolve().parent != folder:
        raise OSError("Analysis file lies outside its reel folder.")
    return path


def time_value(value):
    return type(value) in {int, float} and 0 <= value <= 86400 and math.isfinite(value)


def frame_type(name, data):
    if name == "frame.jpg" and data.startswith(b"\xff\xd8\xff"):
        return FRAME_TYPES[name]
    if name == "frame.png" and data.startswith(b"\x89PNG\r\n\x1a\n"):
        return FRAME_TYPES[name]
    if name == "frame.webp" and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return FRAME_TYPES[name]
    return None


class EvidenceLibrary:
    def __init__(self, root):
        self.root = Path(root)

    def report(self, reel_id):
        try:
            path = report_path(self.root, reel_id, "analysis.json")
            with path.open("rb") as file:
                raw = file.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError("Oversized report.")
            report = json.loads(raw)
            if not isinstance(report, dict) or report.get("schema_version") != 1:
                raise ValueError("Invalid report.")
            source = normalize_url(report.get("source_url"))
            if report.get("reel_shortcode") != reel_id or source is None or source[0] != reel_id:
                raise ValueError("Mismatched report.")
            speech = report.get("speech", {})
            ocr = report.get("ocr", {})
            if not isinstance(speech, dict) or not isinstance(ocr, dict):
                raise ValueError("Invalid analysis.")
            segments = speech.get("segments", [])
            if not isinstance(segments, list):
                raise ValueError("Invalid transcript.")
            segments = [
                {"start_s": s["start_s"], "end_s": s["end_s"], "text": s["text"].strip()[:4000]}
                for s in segments if isinstance(s, dict) and isinstance(s.get("text"), str) and s["text"].strip()
                and time_value(s.get("start_s")) and time_value(s.get("end_s")) and s["end_s"] >= s["start_s"]
            ][:2000]
            text = ocr.get("text")
            text = text.strip()[:18000] if isinstance(text, str) else ""
            frame = report.get("frame")
            name = frame.get("file") if isinstance(frame, dict) else None
            frame_time = frame.get("sample_position_s") if isinstance(frame, dict) else None
            frame_available = isinstance(name, str) and name in FRAME_TYPES and report_path(
                self.root, reel_id, name,
            ).is_file()
            ready = speech.get("status") in {"complete", "no_audio"} and ocr.get("status") == "complete"
            return {"state": "ready" if ready else "partial", "reel_id": reel_id, "source_url": source[1],
                    "segments": segments, "ocr": text,
                    "frame": {"at_s": frame_time if time_value(frame_time) else None, "file": name}
                    if frame_available else None}
        except FileNotFoundError:
            return {"state": "needed", "reel_id": reel_id}
        except (OSError, ValueError, RecursionError):
            return {"state": "unavailable", "reel_id": reel_id}

    def frame(self, reel_id):
        report = self.report(reel_id)
        frame = report.get("frame")
        if frame is None:
            return None
        name = frame["file"]
        try:
            with report_path(self.root, reel_id, name).open("rb") as file:
                data = file.read(10 * 1024 * 1024 + 1)
            mime = frame_type(name, data)
            return (data, mime) if mime and len(data) <= 10 * 1024 * 1024 else None
        except OSError:
            return None

    def ask(self, prompt, posts):
        requested = terms(prompt)
        observations = []
        missing = []
        for post in posts:
            report = self.report(post["reel_id"])
            passages = [
                (s["text"], s["start_s"], "Transcript") for s in report.get("segments", [])
            ]
            if report.get("ocr"):
                passages.append((report["ocr"], report["frame"]["at_s"] if report.get("frame") else None, "On-screen text"))
            if not passages:
                missing.append(post["reel_id"])
                continue
            ranked = sorted(passages, key=lambda s: -len(requested & terms(s[0])))
            selection = ranked[:1 if len(posts) > 2 else 3]
            for text, start, source in selection:
                observations.append({
                    "text": text[:800], "at_s": start, "kind": source, "url": report["source_url"],
                    "reel_id": post["reel_id"],
                })
        if observations:
            relevant = [item for item in observations if requested & terms(item["text"])]
            summary = "These are excerpts from the available reel evidence."
            if requested and not relevant:
                summary = "No excerpt directly matched the question. These are available passages from the selected reels."
            if missing:
                summary += f" {len(missing)} selected reel(s) still need usable analysis."
            return {"title": "Evidence from your reels", "summary": summary,
                    "items": (relevant or observations)[:12], "missing": missing}
        return {"title": "Analysis needed" if posts else "Choose reels to analyze",
                "summary": ("ReelMind has metadata for these reels. A transcript or on-screen evidence report is needed to answer from their content."
                            if posts else "Search your archive first to bring relevant reels into Observatory."),
                "items": [], "missing": missing}


def idea_matches(items, prompt):
    words = terms(prompt)
    if not words:
        return items
    scores = [(len(words & terms((item.get("title") or "") + " " + item["body"])), item) for item in items]
    return [item for score, item in sorted(scores, key=lambda pair: -pair[0]) if score]
