"""Offline synthetic workload. No Instagram requests or speech model downloads."""

import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from src.catalog import local_catalog
from src.context_pack import evidence_pack, size_bytes
from src.extractor import WhisperTranscriber, extract_one


def seed_batch(catalog, count=63):
    posts = [{"shortcode": f"Clip{i}", "url": f"https://www.instagram.com/reel/Clip{i}/",
              "caption": f"AI agents lesson {i}", "saved_timestamp": 1700000000+i, "collection_ids": []}
             for i in range(count)]
    catalog.import_manifest({"posts": posts, "collections": [],
                             "summary": {"files_scanned": 0, "invalid_links": 0, "duplicate_links": 0}})
    return [post["shortcode"] for post in posts]


def measure_pack(catalog, ids):
    topics = ["verify citations", "retry transient errors", "limit tool calls", "request approval",
              "check retrieval quality", "validate inputs", "record provenance"]
    for i, rid in enumerate(ids):
        text = "AI agents should " + topics[i % len(topics)] + "."
        catalog.save_knowledge(rid, status="completed", transcript_text=text, segments=[
            {"start_s": 4, "end_s": 8, "text": text}])
    full = sum(size_bytes(catalog.get_knowledge(ids[i:i+20])) for i in range(0, len(ids), 20))
    start = perf_counter()
    pack = evidence_pack(catalog, "AI agents")
    return {"reviewed": pack["reviewed"], "excerpts": len(pack["items"]), "full_bytes": full,
            "compact_bytes": size_bytes(pack), "elapsed_ms": round(1000*(perf_counter()-start), 2)}


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        catalog = local_catalog(root / "db")
        ids = seed_batch(catalog)
        print(json.dumps(measure_pack(catalog, ids)))
        video = root / "synthetic.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x240:rate=10:duration=3", "-threads", "1", str(video)], check=True)
        transcriber = WhisperTranscriber()
        for rid in ids[:2]:
            result = extract_one(catalog, catalog.get(rid), evidence_dir=root / "evidence",
                                 transcriber=transcriber, local_file=video)
            print(json.dumps({"silent_video_ms": result["timings_ms"], "reused": result["reused"],
                              "ocr": result["ocr_status"]}))


if __name__ == "__main__":
    main()
