"""macOS offline speech and OCR benchmark using generated clips and a temporary catalog."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from src.batch_benchmark import seed_batch
from src.catalog import local_catalog
from src.dashboard import Dashboard
from src.jobs import worker_count


def generate(folder, ids):
    for i, rid in enumerate(ids, 1):
        speech = folder / "voice.aiff"
        speech.unlink(missing_ok=True)
        subprocess.run(["say", "-o", str(speech),
                        f"Agent number {i} checks the source before giving an answer."], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                        "testsrc2=size=320x240:rate=5", "-i", str(speech), "-shortest",
                        "-t", "8", "-threads", "1", "-c:v", "libx264", "-c:a", "aac",
                        str(folder / f"{rid}.mp4")], check=True)


def run(folder, count, workers):
    os.environ["REELMIND_WORKERS"] = str(workers)
    os.environ["REELMIND_MEDIA_DIR"] = str(folder)
    root = folder / f"run-{workers}"
    catalog = local_catalog(root / "db")
    ids = seed_batch(catalog, count)
    dash = Dashboard(catalog, root, evidence_dir=root / "evidence")
    started = perf_counter()
    try:
        dash.analyze_batch(ids, start=True)
    finally:
        dash._analysis_pool.shutdown()
    elapsed = perf_counter() - started
    status = dash.analyze_batch(ids)
    metrics = dash.metrics()
    with catalog.connect() as db:
        spoken, matched = db.execute("""SELECT count(*), sum(lower(transcript_text) LIKE '%source%')
                                        FROM reel_knowledge WHERE transcript_text != ''""").fetchone()
    print(json.dumps({"workers": worker_count(), "wall_s": round(elapsed, 2), **status,
                      "with_speech": spoken, "source_word_matches": matched or 0,
                      "reused": metrics["reused_media"], "stages_ms": metrics["analysis_ms"]}), flush=True)
    if spoken == 0 or status["ready"] != count:
        raise SystemExit("Incomplete run. Check local speech weights, FFmpeg, Tesseract and say.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=63)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.count <= 240:
        parser.error("Choose 1 to 240 clips.")
    os.environ["HF_HUB_OFFLINE"] = "1"
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        generate(directory, [f"Clip{i}" for i in range(args.count)])
        if args.compare:
            run(directory, args.count, 1)
        run(directory, args.count, 2)
