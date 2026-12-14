"""Opt-in transfer of selected text evidence. Never export private paths, cookies or media."""

import argparse
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import httpx

from src.catalog import CatalogError, local_catalog
from src.plugin_upload import UploadError, fetch_export


MAX_BYTES = 4 * 1024 * 1024
FORMAT = "reelmind-evidence-v1"


def validate(document):
    invalid = UploadError("Choose an unmodified ReelMind evidence export of up to 240 reels.")
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise invalid
    rows = document.get("items")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 240:
        raise invalid
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"reel_id", "segments", "ocr_text", "transcript_text"}:
            raise invalid
        rid = row["reel_id"]
        if not isinstance(rid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", rid) or rid in seen:
            raise invalid
        seen.add(rid)
        for field, limit in (("ocr_text", 18000), ("transcript_text", 100000)):
            if not isinstance(row[field], str) or len(row[field]) > limit:
                raise invalid
        if not isinstance(row["segments"], list) or len(row["segments"]) > 1000:
            raise invalid
        for seg in row["segments"]:
            if not isinstance(seg, dict) or set(seg) != {"text", "start_s", "end_s"}:
                raise invalid
            if (not isinstance(seg["text"], str) or not 1 <= len(seg["text"]) <= 4000
                    or type(seg["start_s"]) not in (int, float) or type(seg["end_s"]) not in (int, float)
                    or not 0 <= seg["start_s"] <= seg["end_s"] <= 86400):
                raise invalid
        if row["segments"] and " ".join(s["text"] for s in row["segments"]) != row["transcript_text"]:
            raise invalid
        if not (row["transcript_text"].strip() or row["ocr_text"].strip()):
            raise invalid
    return rows


def export_text(catalog, ids, path):
    if not 1 <= len(ids) <= 240:
        raise CatalogError("Choose up to 240 reels.")
    items = []
    for index in range(0, len(ids), 20):
        for row in catalog.get_knowledge(ids[index:index+20]):
            k = row["knowledge"]
            if k["status"] == "completed" and (k["transcript_text"] or k["ocr_text"]):
                items.append({"reel_id": row["reel_id"], "segments": k["segments"],
                              "ocr_text": k["ocr_text"], "transcript_text": k["transcript_text"]})
    if len(items) != len(ids):
        raise CatalogError("Choose analyzed reels containing speech or screen text.")
    document = {"format": FORMAT, "items": items}
    validate(document)
    data = json.dumps(document, ensure_ascii=False).encode()
    if len(data) > MAX_BYTES:
        raise CatalogError("Select fewer reels to stay within 4 MiB.")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
        handle.write(data)


def import_text(catalog, attachment, hosts, *, transport=None):
    try:
        with TemporaryDirectory() as folder, httpx.Client(timeout=20, trust_env=False, transport=transport) as client:
            path = Path(folder) / "evidence.json"
            fetch_export(client, attachment["download_url"], path, hosts, max_bytes=MAX_BYTES)
            rows = validate(json.loads(path.read_bytes()))
            json.dumps(rows, ensure_ascii=False).encode()
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError, RecursionError, ValueError):
        raise UploadError("Could not read the evidence attachment. Attach a valid export up to 4 MiB.") from None
    return catalog.add_text_evidence(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reel_ids", nargs="+")
    parser.add_argument("--output", default="reel-evidence.json")
    args = parser.parse_args()
    processed = Path(__file__).resolve().parents[1] / "data" / "processed"
    try:
        export_text(local_catalog(processed / "codex"), args.reel_ids, processed / Path(args.output).name)
    except (CatalogError, UploadError, OSError):
        parser.error("Check the selected reels and choose an unused output name in data/processed.")
    print("Evidence saved privately in data/processed.")
