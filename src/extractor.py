"""One-pass batch extractor: URL -> temp MP4 -> keyframes + audio -> SQLite + Observatory evidence."""

import json
import math
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from src.media import MediaError, download_command, fingerprint, run_media


class ExtractionError(RuntimeError):
    pass


def probe_video(path):
    """Return duration_s and has_audio for an MP4 without rejecting silent reels."""
    report = run_media(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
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


def download_reel_mp4(url, destination, cookies=None):
    """Download a reel MP4 into destination, allowing silent/music-only videos."""
    with TemporaryDirectory(dir=destination.parent) as directory:
        work = Path(directory)
        args = [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cache-dir", "--no-playlist",
            "--no-progress", "--playlist-end", "2", "--socket-timeout", "20", "--retries", "1",
            "--fragment-retries", "1", "--extractor-retries", "0", "--retry-sleep", "5",
            "--sleep-requests", "1", "--format", "bv*+ba/b",
            "--merge-output-format", "mp4", "--remux-video", "mp4",
            "--output", str(work / "%(id)s.%(ext)s"),
        ]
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
            if "no video" in message or "no media" in message or "no formats" in message:
                raise MediaError("Instagram did not expose a downloadable video for this post.")
            raise MediaError("Instagram did not return a downloadable video.")
        if len(files) != 1:
            raise MediaError("Expected exactly one MP4 file from yt-dlp.")
        info = probe_video(files[0])
        files[0].chmod(0o600)
        files[0].replace(destination)
        return info


def extract_keyframes(mp4_path, out_dir, *, duration_s, max_frames=6):
    """Extract representative scene-change keyframes (plus fallback midpoint frame)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = out_dir / "keyframe_%02d.jpg"
    try:
        run_media(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(mp4_path),
             "-vf", "select='gt(scene,0.3)'", "-vsync", "vfr", "-frames:v", str(max_frames),
             "-q:v", "3", str(pattern)],
            "FFmpeg could not extract keyframes.",
        )
    except MediaError:
        pass
    frames = sorted(out_dir.glob("keyframe_*.jpg"))
    if not frames:
        midpoint = max(0.0, min(duration_s * 0.5, max(0.0, duration_s - 0.1)))
        fallback = out_dir / "keyframe_01.jpg"
        run_media(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{midpoint:.2f}", "-i", str(mp4_path),
             "-frames:v", "1", "-q:v", "3", str(fallback)],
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
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode:
        return []
    return proc.stdout.splitlines()


def ocr_frames(frame_paths):
    """Run local Tesseract OCR across keyframes in parallel and deduplicate lines."""
    if not frame_paths or shutil.which("tesseract") is None:
        return "unavailable" if shutil.which("tesseract") is None else "complete", ""
    if len(frame_paths) == 1:
        frame_outputs = [_ocr_single_frame(frame_paths[0])]
    else:
        with ThreadPoolExecutor(max_workers=min(4, len(frame_paths))) as pool:
            frame_outputs = list(pool.map(_ocr_single_frame, frame_paths))
    seen = set()
    lines = []
    for raw_lines in frame_outputs:
        for raw_line in raw_lines:
            clean = " ".join(raw_line.split())
            key = clean.casefold()
            if len(clean) >= 2 and key not in seen:
                seen.add(key)
                lines.append(clean)
    return "complete", "\n".join(lines)[:18000]


def _decode_audio_ffmpeg(audio_path, sampling_rate=16000):
    """Decode audio_path to mono float32 PCM via ffmpeg, bypassing PyAV's av.open."""
    import numpy as np

    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(audio_path),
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


class WhisperTranscriber:
    """Lazy-loaded local faster-whisper transcriber reused across a batch."""

    def __init__(self, model_size="base"):
        self.model_size = model_size
        self._model = None
        self._available = None
        self._load_lock = Lock()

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
            self._model = WhisperModel(self.model_size, device="auto", compute_type="int8")
            self._available = True
            return True

    def transcribe(self, audio_path):
        if not self.warmup():
            return "unavailable", []

        sampling_rate = getattr(getattr(self._model, "feature_extractor", None), "sampling_rate", 16000)
        audio = _decode_audio_ffmpeg(audio_path, sampling_rate=sampling_rate)
        if audio.size == 0:
            return "no_audio", []

        raw_segments, _ = self._model.transcribe(audio, vad_filter=True)
        segments = []
        for seg in raw_segments:
            text = (seg.text or "").strip()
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
    sample_pos = round(duration_s * 0.5, 2) if duration_s else 0.0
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
    (folder / "analysis.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def upload_to_drive(drive, shortcode, mp4_path):
    """Upload MP4 to Google Drive and return its file ID."""
    size, checksum = fingerprint(mp4_path)
    file_id = drive.reserve_id()
    metadata = drive.upload(file_id, shortcode, mp4_path)
    if metadata.get("id") != file_id or metadata.get("size") != str(size) or metadata.get("md5Checksum") != checksum:
        raise ExtractionError("Google Drive upload verification failed.")
    return file_id


def extract_one(catalog, post, *, evidence_dir, transcriber, cookies=None, drive=None, max_frames=6,
                on_stage=None):
    """Download, extract audio + keyframes, transcribe, OCR, and persist in one pass."""
    def report_stage(stage, message):
        if on_stage is not None:
            on_stage(stage, message)

    shortcode = post["reel_id"]
    url = post["url"]
    reel_evidence = Path(evidence_dir) / shortcode
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        mp4_path = work / f"{shortcode}.mp4"
        report_stage("downloading", "Downloading reel video…")
        info = download_reel_mp4(url, mp4_path, cookies=cookies)
        drive_id = upload_to_drive(drive, shortcode, mp4_path) if drive is not None else None

        def run_visual():
            frames_out = extract_keyframes(mp4_path, reel_evidence, duration_s=info["duration_s"], max_frames=max_frames)
            status_out, text_out = ocr_frames(frames_out)
            return frames_out, status_out, text_out

        if info["has_audio"]:
            report_stage("analyzing", "Extracting frames & transcribing speech…")
            with ThreadPoolExecutor(max_workers=2) as pool:
                visual_future = pool.submit(run_visual)
                audio_future = pool.submit(transcriber.transcribe, mp4_path)
                frames, ocr_status, ocr_text = visual_future.result()
                speech_status, segments = audio_future.result()
        else:
            report_stage("frames", "Extracting keyframes and on-screen text…")
            frames, ocr_status, ocr_text = run_visual()
            speech_status, segments = "no_audio", []

    report_stage("saving", "Saving transcript and evidence…")
    transcript_text = " ".join(seg["text"] for seg in segments)
    write_evidence_report(
        evidence_dir, shortcode, url,
        speech_status=speech_status, segments=segments,
        ocr_status=ocr_status, ocr_text=ocr_text,
        duration_s=info["duration_s"], frame_count=len(frames),
    )
    catalog.save_knowledge(
        shortcode,
        status="completed",
        transcript_text=transcript_text,
        ocr_text=ocr_text,
        segments=segments,
        frame_count=len(frames),
        duration_s=info["duration_s"],
        drive_id=drive_id,
    )
    return {
        "reel_id": shortcode,
        "status": "completed",
        "duration_s": info["duration_s"],
        "frames": len(frames),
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
