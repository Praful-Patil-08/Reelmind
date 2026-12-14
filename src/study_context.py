"""Read private analysis artifacts and retrieve evidence for scoped inquiries."""

import hashlib
import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from functools import lru_cache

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


def clean_ocr_text(text):
    """Filter out garbled OCR lines/fragments while preserving readable on-screen text."""
    if not isinstance(text, str):
        return ""
    kept_lines = []
    for raw_line in text.splitlines():
        line = re.sub(r"[—–\-_]{3,}", " ", raw_line).strip()
        if not line:
            continue
        tokens = re.findall(r"[A-Za-z0-9]+", line)
        if not tokens:
            continue
        real_words = [tok for tok in tokens if len(tok) >= 3 and any(ch.isalpha() for ch in tok)]
        if len(real_words) >= 2 and (len(real_words) / len(tokens)) >= 0.45:
            kept_lines.append(" ".join(line.split()))
        elif len(real_words) == 1 and len(tokens) == 1 and len(real_words[0]) >= 4:
            kept_lines.append(real_words[0])
    cleaned = "\n".join(kept_lines).strip()
    all_tokens = re.findall(r"[A-Za-z0-9]+", cleaned)
    all_real = [tok for tok in all_tokens if len(tok) >= 3 and any(ch.isalpha() for ch in tok)]
    if len(all_real) < 2:
        return ""
    return cleaned


class EvidenceLibrary:
    def __init__(self, root):
        self.root = Path(root)
        self._fp_cache = {}

    def ready(self, reel_id):
        """Avoid decoding all completed transcripts on every status poll."""
        try:
            stat = report_path(self.root, reel_id, "analysis.json").stat()
        except OSError:
            return False
        return self._ready_at(reel_id, stat.st_ino, stat.st_mtime_ns, stat.st_size)

    @lru_cache(maxsize=512)
    def _ready_at(self, reel_id, inode, modified, size):
        return self.report(reel_id)["state"] == "ready"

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

    def frame_fingerprint(self, reel_id):
        """Compute a cached perceptual dHash (or SHA-256 fallback) for a reel's frame."""
        report = self.report(reel_id)
        frame = report.get("frame")
        if frame is None:
            return None
        path = report_path(self.root, reel_id, frame["file"])
        try:
            stat = path.stat()
        except OSError:
            return None
        cache_key = (reel_id, stat.st_mtime_ns, stat.st_size)
        if cache_key in self._fp_cache:
            return self._fp_cache[cache_key]

        fingerprint = None
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            try:
                proc = subprocess.run(
                    [ffmpeg_bin, "-v", "error", "-i", str(path), "-vf", "scale=9:8,format=gray", "-f", "rawvideo", "-"],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                if proc.returncode == 0 and len(proc.stdout) == 72:
                    bits = 0
                    pixels = proc.stdout
                    for row in range(8):
                        offset = row * 9
                        for col in range(8):
                            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
                    fingerprint = ("dhash", bits)
            except (OSError, subprocess.SubprocessError):
                fingerprint = None

        if fingerprint is None:
            try:
                fingerprint = ("sha256", hashlib.sha256(path.read_bytes()).hexdigest())
            except OSError:
                return None

        self._fp_cache[cache_key] = fingerprint
        return fingerprint

    def ask(self, prompt, posts):
        requested = terms(prompt)
        observations = []
        missing = []
        for post in posts:
            report = self.report(post["reel_id"])
            knowledge = post.get("knowledge", {})
            passages = [
                (s["text"], s["start_s"], "Transcript")
                for s in (report.get("segments") or knowledge.get("segments", []))
            ]
            if not passages and knowledge.get("transcript_text"):
                passages.append((knowledge["transcript_text"], None, "Transcript"))
            ocr = clean_ocr_text(report.get("ocr") or knowledge.get("ocr_text") or "")
            if ocr:
                passages.append((ocr, None, "On-screen text"))
            caption = (post.get("caption") or "").strip()
            if not passages:
                missing.append(post["reel_id"])
                if caption:
                    passages.append((caption, None, "Caption"))
            if not passages:
                continue
            ranked = sorted(passages, key=lambda s: -len(requested & terms(s[0])))
            selection = ranked[:1 if len(posts) > 2 else 3]
            for text, start, source in selection:
                observations.append({
                    "text": text[:800], "at_s": start, "kind": source, "url": report.get("source_url") or post["url"],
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


def frames_match(fp_a, fp_b, max_distance=5):
    """Return True when two frame fingerprints represent the same visual frame."""
    if not fp_a or not fp_b:
        return False
    if fp_a[0] == "dhash" and fp_b[0] == "dhash":
        return (fp_a[1] ^ fp_b[1]).bit_count() <= max_distance
    return fp_a == fp_b


def idea_matches(items, prompt):
    words = terms(prompt)
    if not words:
        return items
    scores = [(len(words & terms((item.get("title") or "") + " " + item["body"])), item) for item in items]
    return [item for score, item in sorted(scores, key=lambda pair: -pair[0]) if score]


def fix_mojibake(text):
    """Repair double-encoded UTF-8 sequences common in Instagram JSON exports."""
    if not text or not any(marker in text for marker in ("â", "Ã", "ð")):
        return text
    for encoding in ("cp1252", "latin1"):
        try:
            return text.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    for bad, good in (("â€œ", "“"), ("â€\x9d", "”"), ("â€™", "’"), ("â€˜", "‘"), ("â€“", "–"), ("â€”", "—"), ("â€", "”")):
        text = text.replace(bad, good)
    return text
