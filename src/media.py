"""Download and validate the media used by the single-reel pilot."""

import hashlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


class MediaError(RuntimeError):
    pass


def fingerprint(path):
    digest = hashlib.md5(usedforsecurity=False)  # Matches Drive's content checksum.
    size = 0
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def run_media(args, failure, timeout=600):
    try:
        result = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
    except FileNotFoundError as exc:
        raise MediaError(f"{args[0]} is required for this operation.") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaError("The media operation timed out.") from exc
    if result.returncode:
        raise MediaError(failure)
    return result.stdout


def validate_mp4(path, *, decode=False):
    report = run_media(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        "FFprobe could not read the downloaded video.",
    )
    info = json.loads(report)
    container = info.get("format", {})
    try:
        duration = float(container.get("duration", 0))
    except (TypeError, ValueError):
        duration = 0
    streams = info.get("streams", [])
    has_video = any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
                    for s in streams)
    if "mp4" not in container.get("format_name", "").split(",") or not math.isfinite(duration) or duration <= 0:
        raise MediaError("The file is not a readable MP4 with a positive duration.")
    if not has_video:
        raise MediaError("The selected post did not produce a video stream.")
    if not any(s.get("codec_type") == "audio" for s in streams):
        raise MediaError("The selected video has no audio stream.")
    if decode:
        run_media(
            ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path),
             "-map", "0:V", "-map", "0:a", "-f", "null", "-"],
            "FFmpeg found a decoding error in the downloaded video.",
        )


def download_mp4(url, destination, cookies=None):
    with TemporaryDirectory(dir=destination.parent) as directory:
        work = Path(directory)
        args = [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cache-dir", "--no-playlist",
            "--no-progress", "--playlist-end", "2", "--socket-timeout", "20", "--retries", "1",
            "--fragment-retries", "1", "--extractor-retries", "0", "--retry-sleep", "5",
            "--sleep-requests", "1", "--format", "bv*+ba/b",
            "--merge-output-format", "mp4", "--remux-video", "mp4", "--output", str(work / "%(id)s.%(ext)s"),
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
            if "no module named yt_dlp" in message:
                raise MediaError("Install the Phase 2 requirements in the active Python environment.")
            if "429" in message or "rate-limit" in message or "rate limit" in message:
                raise MediaError("Instagram reported rate limiting. Wait before retrying this reel.")
            if "login" in message or "log in" in message or "cookies" in message:
                raise MediaError("Instagram may require normal sign-in for this reel. Check access in your browser.")
            if "no video" in message or "no media" in message or "no formats" in message:
                raise MediaError("Instagram did not expose a downloadable video for this post.")
            raise MediaError("Instagram did not return a downloadable video. The post may be unavailable or unsupported.")
        if len(files) != 1:
            raise MediaError("The pilot requires a post containing exactly one downloadable MP4.")
        validate_mp4(files[0], decode=True)
        files[0].chmod(0o600)
        files[0].replace(destination)


def download_command(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=600)
    except subprocess.TimeoutExpired as exc:
        raise MediaError("The Instagram download timed out.") from exc


def extract_audio(source, destination):
    run_media(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(source),
         "-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", str(destination)],
        "FFmpeg could not extract the audio track.",
    )
