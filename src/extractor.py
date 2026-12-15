"""One-pass batch extractor: URL -> temp MP4 -> keyframes + audio -> SQLite + Observatory evidence."""

import hashlib
import json
from collections import OrderedDict
import math
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from src.media import MediaError, download_command, fingerprint, run_media
from src.study_context import clean_ocr_text


class ExtractionError(RuntimeError):
    pass


def probe_video(path):
    """Return duration_s and has_audio for an MP4 without rejecting silent reels."""
    report = run_media(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-f", "mov",
         "-show_streams", "-show_format", "-of", "json", str(path)],
        "FFprobe could not read the downloaded video.",
    )
    info = json.loads(report)
    container = info.get("format", {})
    try:
        duration = float(container.get("duration", 0))
    except (TypeError, ValueError):
        duration = 0.0
    streams = info.get("streams", [])
    has_video = any(
        s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        for s in streams
    )
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    if not has_video or not math.isfinite(duration) or duration <= 0:
        raise MediaError("The downloaded file is not a readable video.")
    return {"duration_s": duration, "has_audio": has_audio}


def download_reel_mp4(url, destination, cookies=None, *, max_bytes=None):
    """Download a reel MP4 into destination, allowing silent/music-only videos."""
    with TemporaryDirectory(dir=destination.parent) as directory:
        work = Path(directory)
        args = [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cache-dir", "--no-playlist",
            "--no-progress", "--playlist-end", "2", "--socket-timeout", "20", "--retries", "1",
            "--fragment-retries", "1", "--extractor-retries", "0", "--retry-sleep", "5",
            "--sleep-requests", "1", "--format", "b[height<=360]/bv*[height<=480]+ba/b[height<=480]/bv*+ba/b",
            "--merge-output-format", "mp4", "--remux-video", "mp4",
            "--output", str(work / "%(id)s.%(ext)s"),
        ]
        if max_bytes:
            args.extend(["--max-filesize", str(max_bytes)])
        if cookies is not None:
            copy = work / "session.cookies"
            shutil.copyfile(cookies, copy)
            copy.chmod(0o600)
            args.extend(["--cookies", str(copy)])
        result = download_command([*args, "--", url])
        files = list(work.glob("*.mp4"))
        if result.returncode:
            message = result.stderr.lower()
            if "429" in message or "rate-limit" in message or "rate limit" in message:
                raise MediaError("Instagram reported rate limiting. Wait before retrying.")
            if "login" in message or "log in" in message or "cookies" in message:
                raise MediaError("Instagram requires sign-in for this reel. Pass --cookies.")
            if "unable to download webpage" in message or "timed out" in message or "connection" in message:
                raise MediaError("Could not reach Instagram. Check your internet connection and retry.")
            if "404" in message or "not available" in message or "removed" in message or "deleted" in message:
                raise MediaError("This post is no longer available on Instagram.")
            if "no video" in message or "no media" in message or "no formats" in message:
                raise MediaError("Instagram did not expose a downloadable video for this post.")
            raise MediaError("Instagram did not return a downloadable video.")
        if len(files) != 1:
            raise MediaError("Expected exactly one MP4 file from yt-dlp.")
        if max_bytes and files[0].stat().st_size > max_bytes:
            raise MediaError("The reel exceeded the server download limit.")
        info = probe_video(files[0])
        files[0].chmod(0o600)
        files[0].replace(destination)
        return info


def download_post_thumbnail(url, destination, cookies=None):
    """Fallback for photo/carousel posts: download post image/thumbnail as frame.jpg."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        work = Path(directory)
        args = [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cache-dir", "--no-playlist",
            "--no-progress", "--socket-timeout", "20", "--retries", "1",
            "--write-thumbnail", "--convert-thumbnails", "jpg", "--skip-download",
            "--output", str(work / "%(id)s.%(ext)s"),
        ]
        if cookies is not None:
            copy = work / "session.cookies"
            shutil.copyfile(cookies, copy)
            copy.chmod(0o600)
            args.extend(["--cookies", str(copy)])
        result = download_command([*args, "--", url])
        if result.returncode:
            return False
        images = [p for p in work.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}]
        if not images:
            return False
        src = images[0]
        if src.suffix.lower() != ".jpg":
            converted = work / "converted.jpg"
            run_media(["ffmpeg", "-nostdin", "-threads", "1", "-filter_threads", "1", "-y", "-i", str(src), "-frames:v", "1", str(converted)], "Could not convert post image.")
            src = converted
        src.chmod(0o600)
        src.replace(destination)
        return True


def extract_keyframes(mp4_path, out_dir, *, duration_s, max_frames=3):
    """Extract representative keyframes via fast timestamp seeks without full-video decode."""
    out_dir.mkdir(parents=True, exist_ok=True)
    count = max(1, min(int(max_frames or 3), 3))
    if duration_s and duration_s >= 1.5 and count > 1:
        ratios = [0.2, 0.5, 0.8][:count]
    else:
        ratios = [0.5]
    frames = []
    for index, ratio in enumerate(ratios, start=1):
        ts = max(0.0, min(duration_s * ratio, max(0.0, duration_s - 0.1))) if duration_s else 0.0
        target = out_dir / f"keyframe_{index:02d}.jpg"
        try:
            run_media(
                ["ffmpeg", "-nostdin", "-threads", "1", "-filter_threads", "1", "-v", "error",
                 "-ss", f"{ts:.2f}", "-protocol_whitelist", "file,pipe", "-f", "mov", "-i", str(mp4_path),
                 "-vf", "scale='min(720,iw)':-2", "-frames:v", "1", "-q:v", "4", str(target)],
                "FFmpeg could not extract keyframes.",
            )
            if target.is_file():
                frames.append(target)
        except MediaError:
            continue
    if not frames:
        midpoint = max(0.0, min(duration_s * 0.5, max(0.0, duration_s - 0.1))) if duration_s else 0.0
        fallback = out_dir / "keyframe_01.jpg"
        run_media(
            ["ffmpeg", "-nostdin", "-threads", "1", "-filter_threads", "1", "-v", "error", "-ss", f"{midpoint:.2f}", "-protocol_whitelist", "file,pipe", "-f", "mov", "-i", str(mp4_path),
             "-vf", "scale='min(720,iw)':-2", "-frames:v", "1", "-q:v", "4", str(fallback)],
            "FFmpeg could not extract a fallback frame.",
        )
        if fallback.is_file():
            frames = [fallback]
    if frames:
        shutil.copyfile(frames[0], out_dir / "frame.jpg")
    return frames


def _ocr_single_frame(path):
    try:
        proc = subprocess.run(
            ["tesseract", str(path), "stdout", "--psm", "6"],
            capture_output=True, text=True, errors="replace", timeout=30,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode:
        return None
    return proc.stdout.splitlines()


def ocr_frames(frame_paths):
    """Run local Tesseract OCR sequentially across keyframes to keep CPU/heat low."""
    if not frame_paths or shutil.which("tesseract") is None:
        return "unavailable" if shutil.which("tesseract") is None else "complete", ""
    unique = {}
    for path in frame_paths:
        unique.setdefault(hashlib.sha256(path.read_bytes()).digest(), path)
    frame_outputs = [_ocr_single_frame(path) for path in unique.values()]
    seen = set()
    lines = []
    for raw_lines in frame_outputs:
        for raw_line in raw_lines or []:
            clean = " ".join(raw_line.split())
            key = clean.casefold()
            if len(clean) >= 2 and key not in seen:
                seen.add(key)
                lines.append(clean)
    return ("unavailable" if None in frame_outputs else "complete"), "\n".join(lines)[:18000]


def _decode_audio_ffmpeg(audio_path, sampling_rate=16000):
    """Decode audio_path to mono float32 PCM via ffmpeg, bypassing PyAV's av.open."""
    import numpy as np

    cmd = [
        "ffmpeg", "-nostdin", "-threads", "1", "-filter_threads", "1", "-v", "error",
        "-protocol_whitelist", "file,pipe", "-i", str(audio_path),
        "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(sampling_rate), "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600)
    except FileNotFoundError as exc:
        raise MediaError("ffmpeg is required for this operation.") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaError("The media operation timed out.") from exc
    if proc.returncode:
        raise MediaError("FFmpeg could not decode the audio track.")
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def _clean_latin_text(text):
    """Keep readable English/Hinglish (Latin) text and drop stray non-Latin scripts."""
    cleaned = re.sub(r"[^\x20-\x7E\n]+", " ", text or "")
    return " ".join(cleaned.split()).strip()


class WhisperTranscriber:
    """Lazy-loaded local faster-whisper transcriber reused across a batch."""

    def __init__(self, model_size="base"):
        self.model_size = model_size
        self._model = None
        self._available = None
        self._load_lock = Lock()
        self._infer_lock = Lock()
        self.cache = OrderedDict()
        self.cache_lock = Lock()
        self.media_locks = [Lock() for _ in range(32)]

    def cached_analysis(self, catalog_path, video, max_frames, analyze):
        """Reuse complete results in this model instance, scoped to one catalog."""
        with video.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").digest()
        key = (catalog_path.resolve(), digest, self.model_size, max_frames)
        # Striped locks bound coordination overhead and coalesce simultaneous duplicates.
        with self.media_locks[digest[0] % len(self.media_locks)]:
            with self.cache_lock:
                if key in self.cache:
                    self.cache.move_to_end(key)
                    return self.cache[key], True
            result = analyze()
            _, poster, ocr_status, _, speech_status, segments = result
            if (poster and ocr_status == "complete" and speech_status in {"complete", "no_audio"}
                    and len(poster) <= 512000 and len(str(segments)) <= 100000):
                with self.cache_lock:
                    self.cache[key] = result
                    if len(self.cache) > 64:
                        self.cache.popitem(last=False)
            return result, False

    def warmup(self):
        """Load the Whisper model once so the first transcription avoids cold start."""
        with self._load_lock:
            if self._available is False:
                return False
            if self._model is not None:
                return True
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                self._available = False
                return False
            self._model = WhisperModel(self.model_size, device="auto", compute_type="int8", cpu_threads=2, num_workers=1)
            self._available = True
            return True

    def transcribe(self, audio_path):
        if not self.warmup():
            return "unavailable", []

        sampling_rate = getattr(getattr(self._model, "feature_extractor", None), "sampling_rate", 16000)
        audio = _decode_audio_ffmpeg(audio_path, sampling_rate=sampling_rate)
        if audio.size == 0:
            return "no_audio", []

        with self._infer_lock:
            raw_segments, _ = self._model.transcribe(
                audio,
                vad_filter=True,
                language="en",
                initial_prompt="English and Hinglish (Hindi written in Latin script) technical explanation.",
            )
            segments = []
            for seg in raw_segments:
                text = _clean_latin_text(seg.text or "")
                if text:
                    segments.append({
                        "start_s": round(float(seg.start), 2),
                        "end_s": round(float(seg.end), 2),
                        "text": text[:4000],
                    })
        return ("complete" if segments else "no_audio"), segments


def write_evidence_report(evidence_dir, shortcode, source_url, *, speech_status, segments,
                          ocr_status, ocr_text, duration_s, frame_count):
    """Write analysis.json matching Observatory's EvidenceLibrary schema_version=1."""
    folder = Path(evidence_dir) / shortcode
    folder.mkdir(parents=True, exist_ok=True)
    frame_file = "frame.jpg" if (folder / "frame.jpg").is_file() else None
    sample_pos = round(duration_s * (0.2 if frame_count > 1 else 0.5), 2) if duration_s else 0.0
    payload = {
        "schema_version": 1,
        "reel_shortcode": shortcode,
        "source_url": source_url,
        "speech": {
            "status": speech_status,
            "segments": segments,
        },
        "ocr": {
            "status": ocr_status,
            "text": ocr_text,
        },
        "frame": {
            "file": frame_file,
            "sample_position_s": sample_pos,
            "count": frame_count,
        } if frame_file else None,
    }
    with TemporaryDirectory(dir=folder) as staging:
        report = Path(staging) / "analysis.json"
        report.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        report.replace(folder / "analysis.json")


def upload_to_drive(drive, shortcode, mp4_path):
    """Upload MP4 to Google Drive and return its file ID."""
    size, checksum = fingerprint(mp4_path)
    file_id = drive.reserve_id()
    metadata = drive.upload(file_id, shortcode, mp4_path)
    if metadata.get("id") != file_id or metadata.get("size") != str(size) or metadata.get("md5Checksum") != checksum:
        raise ExtractionError("Google Drive upload verification failed.")
    return file_id


def extract_one(catalog, post, *, evidence_dir, transcriber, cookies=None, drive=None, max_frames=3,
                on_stage=None, local_file=None, max_download_bytes=None):
    """Download, extract audio + keyframes, transcribe, OCR, and persist in one pass."""
    def report_stage(stage, message):
        if on_stage is not None:
            on_stage(stage, message)

    timings = {}
    def timed(key, operation, *args, **kwargs):
        start = time.perf_counter()
        result = operation(*args, **kwargs)
        timings[key] = round(1000 * (time.perf_counter() - start))
        return result

    started = time.perf_counter()
    reused = False
    shortcode = post["reel_id"]
    url = post["url"]
    reel_evidence = Path(evidence_dir) / shortcode
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        mp4_path = work / f"{shortcode}.mp4"
        try:
            if local_file is None:
                report_stage("downloading", "Downloading reel video…")
                download_options = {"max_bytes": max_download_bytes} if max_download_bytes else {}
                info = timed("download", download_reel_mp4, url, mp4_path, cookies=cookies, **download_options)
            else:
                mp4_path = Path(local_file)
                info = timed("probe", probe_video, mp4_path)
            if info["duration_s"] > 600:
                raise ExtractionError("Choose a clip of ten minutes or less.")
            drive_id = upload_to_drive(drive, shortcode, mp4_path) if drive is not None else None

            def run_visual():
                frames_out = timed("frames", extract_keyframes, mp4_path, work, duration_s=info["duration_s"], max_frames=max_frames)
                status_out, text_out = timed("ocr", ocr_frames, frames_out)
                return len(frames_out), frames_out[0].read_bytes() if frames_out else None, status_out, text_out

            def analyze():
                if info["has_audio"]:
                    report_stage("analyzing", "Reading this reel…")
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        visual = pool.submit(run_visual)
                        speech = timed("speech", transcriber.transcribe, mp4_path)
                        return (*visual.result(), *speech)
                report_stage("frames", "Reading this reel…")
                return (*run_visual(), "no_audio", [])

            if hasattr(transcriber, "cached_analysis"):
                result, reused = transcriber.cached_analysis(catalog.path, mp4_path, max_frames, analyze)
            else:
                result = analyze()
            frame_count, poster, ocr_status, ocr_text, speech_status, segments = result
            if poster:
                reel_evidence.mkdir(parents=True, exist_ok=True)
                (reel_evidence / "frame.jpg").write_bytes(poster)
        except MediaError as exc:
            if local_file is not None:
                raise
            if ("did not expose a downloadable video" not in str(exc)
                    and "did not return a downloadable video" not in str(exc)):
                raise
            report_stage("frames", "No video stream; extracting post image…")
            frame_dest = reel_evidence / "frame.jpg"
            if not download_post_thumbnail(url, frame_dest, cookies=cookies):
                raise
            info = {"duration_s": 0.0, "has_audio": False}
            drive_id = None
            frame_count = 1
            ocr_status, ocr_text = timed("ocr", ocr_frames, [frame_dest])
            speech_status, segments = "no_audio", []

    report_stage("saving", "Saving transcript and evidence…")
    ocr_text = clean_ocr_text(ocr_text)
    transcript_text = " ".join(seg["text"] for seg in segments)
    complete = ocr_status == "complete" and speech_status in {"complete", "no_audio"}
    status = "completed" if complete else "partial"
    catalog.save_knowledge(
        shortcode,
        status=status,
        transcript_text=transcript_text,
        ocr_text=ocr_text,
        segments=segments,
        frame_count=frame_count,
        duration_s=info["duration_s"],
        drive_id=drive_id,
    )
    write_evidence_report(
        evidence_dir, shortcode, url,
        speech_status=speech_status, segments=segments,
        ocr_status=ocr_status, ocr_text=ocr_text,
        duration_s=info["duration_s"], frame_count=frame_count,
    )
    return {
        "reel_id": shortcode,
        "timings_ms": {**timings, "total": round(1000 * (time.perf_counter() - started))},
        "reused": reused,
        "status": status,
        "duration_s": info["duration_s"],
        "frames": frame_count,
        "segments": len(segments),
        "speech_status": speech_status,
        "ocr_status": ocr_status,
        "drive_id": drive_id,
    }


def extract_batch(catalog, posts, *, evidence_dir, cookies=None, drive=None,
                  whisper_model="base", max_frames=6, delay_s=1.0):
    """Run extract_one across a list of posts, persisting failures without halting the batch."""
    transcriber = WhisperTranscriber(whisper_model)
    results = []
    for index, post in enumerate(posts):
        if index > 0 and delay_s > 0:
            time.sleep(delay_s)
        try:
            results.append(extract_one(
                catalog, post, evidence_dir=evidence_dir, transcriber=transcriber,
                cookies=cookies, drive=drive, max_frames=max_frames,
            ))
        except (MediaError, ExtractionError, OSError) as exc:
            catalog.save_knowledge(post["reel_id"], status="failed", error=str(exc))
            results.append({"reel_id": post["reel_id"], "status": "failed", "error": str(exc)})
    return results
