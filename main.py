"""Command-line entry point for ReelMind."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from src.parser import ExportError, default_exports, scan_exports


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
MANIFEST = ROOT / "data" / "processed" / "reel_manifest.json"


def write_manifest(manifest):
    if MANIFEST.parent.resolve() != MANIFEST.parent:
        raise OSError("The manifest directory must be inside the project.")
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=MANIFEST.parent, delete=False)
    try:
        with temporary:
            json.dump(manifest, temporary, ensure_ascii=True, indent=2)
            temporary.write("\n")
        Path(temporary.name).replace(MANIFEST)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def scan_command(cli, exports, collections_path=None):
    paths = exports or default_exports(RAW, collections_path)
    if not paths:
        cli.error("Place a saved-post or saved-collection export in data/raw/ or provide its path.")

    try:
        manifest = scan_exports(dict.fromkeys(path.resolve() for path in paths))
    except (ExportError, OSError, RuntimeError) as exc:
        cli.error(str(exc) if isinstance(exc, ExportError) else "Could not open an input file.")
    try:
        write_manifest(manifest)
    except OSError:
        cli.error("Could not write the private manifest to data/processed/.")

    summary = manifest["summary"]
    print(f"Scanned {summary['files_scanned']} exports")
    print(f"Saved-post rows: {summary['saved_posts_rows']:,} | Collections: {summary['collection_rows']:,}")
    print(f"Unique posts: {summary['unique_posts']:,} | Duplicate links: {summary['duplicate_links']:,} "
          f"| Invalid or missing links: {summary['invalid_links']:,}")
    for route, count in summary["routes"].items():
        print(f"/{route}/ links: {count:,}")
    print("Private manifest: data/processed/reel_manifest.json")
    return 0


def pilot_command(cli, args):
    from sqlite3 import Error as CatalogError

    from src.media import MediaError
    from src.pilot import (PilotError, archive_one, extract_archived_audio, find_reel,
                           open_catalog, private_directory, validate_shortcode)

    try:
        from google.auth.exceptions import GoogleAuthError
        from googleapiclient.errors import HttpError
        from httplib2 import HttpLib2Error

        from src.drive import DriveError, connect_drive
    except ImportError:
        cli.error("Install the Phase 2 requirements in the active Python environment.")

    try:
        validate_shortcode(args.shortcode)
        work = private_directory(MANIFEST.parent / "pilot")
        private = private_directory(RAW.parent / "private")
        with open_catalog(work) as db:
            if args.command == "download":
                url = find_reel(MANIFEST, args.shortcode)
                message = archive_one(db, connect_drive(private), args.shortcode, url, work, args.cookies)
            else:
                message = extract_archived_audio(db, connect_drive(private), args.shortcode, work)
    except (DriveError, MediaError, PilotError) as exc:
        cli.error(str(exc))
    except HttpError as exc:
        cli.error(f"Google Drive returned HTTP {exc.resp.status}. Check access, quota, or the service status.")
    except (GoogleAuthError, HttpLib2Error, OSError, CatalogError):
        cli.error("The pilot could not access Google Drive or its local files. Check connectivity and file permissions.")

    print(message)
    return 0


def extract_command(cli, args, collections_path=None, exports_dir=None, evidence_dir=None):
    from datetime import datetime, timedelta, timezone

    from src.catalog import Catalog, CatalogError
    from src.extractor import extract_batch
    from src.parser import default_exports, scan_exports
    from src.pilot import private_directory

    catalog = Catalog(MANIFEST.parent / "codex", "local", "codex")
    if not catalog.path.is_file():
        paths = default_exports(RAW, collections_path)
        if paths:
            manifest = scan_exports(paths, include_captions=True)
            catalog.import_manifest(manifest)

    if args.shortcode:
        post = catalog.get(args.shortcode)
        if post is None:
            cli.error(f"Reel '{args.shortcode}' was not found in the local catalog.")
        posts = [post]
    else:
        saved_after = None
        if args.days is not None:
            saved_after = (datetime.now(timezone.utc) - timedelta(days=args.days)).date().isoformat()
        try:
            posts = catalog.list_pending_reels(
                collection=args.collection,
                saved_after=saved_after,
                limit=args.limit,
                include_failed=args.include_failed,
            )
        except CatalogError as exc:
            cli.error(str(exc))

    if not posts:
        print("No matching reels need extraction.")
        return 0

    drive = None
    if args.drive:
        try:
            from src.drive import DriveError, connect_drive
            drive = connect_drive(private_directory(RAW.parent / "private"))
        except ImportError:
            cli.error("Install requirements.txt to enable Google Drive archiving.")
        except DriveError as exc:
            cli.error(str(exc))

    target_evidence = evidence_dir or (MANIFEST.parent / "evidence")
    results = extract_batch(
        catalog,
        posts,
        evidence_dir=target_evidence,
        cookies=args.cookies,
        drive=drive,
        whisper_model=args.whisper_model,
        max_frames=args.max_frames,
    )
    ok = sum(1 for item in results if item["status"] == "completed")
    partial = sum(item["status"] == "partial" for item in results)
    failed = len(results) - ok - partial
    print(f"Processed {len(results)} reel(s): {ok} completed, {partial} partial, {failed} failed.")
    return 0 if ok or not failed else 1


def main(argv=None):
    cli = argparse.ArgumentParser(description="ReelMind local tools and MCP preview")
    commands = cli.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="scan exports and write a private manifest")
    scan.add_argument("exports", nargs="*", type=Path, help="JSON files to scan in place of the default exports")
    demo = commands.add_parser("demo", help="try the MCP tools locally using synthetic data")
    demo.add_argument("--interactive", action="store_true", help="open the demo prompt even with piped input")
    commands.add_parser("benchmark", help="compare retrieval on synthetic records")
    commands.add_parser("showcase", help="serve the synthetic Recall demo on localhost")
    commands.add_parser("mcp", help="serve the local ReelMind tools over stdio for Codex")
    dashboard = commands.add_parser("dashboard", help="open the local saved-post dashboard")
    dashboard.add_argument("--port", type=int, default=8765, help="local port (default: 8765)")
    dashboard.add_argument("--lan", action="store_true", help="bind to local Wi-Fi so your phone can open it")

    download = commands.add_parser("download", help="archive one selected reel in Google Drive")
    download.add_argument("--shortcode", required=True, help="post shortcode from your export")
    download.add_argument("--cookies", type=Path, help="optional local cookie file for your own Instagram session")
    extract = commands.add_parser("extract-audio", help="fetch one archived reel and save its audio locally")
    extract.add_argument("--shortcode", required=True, help="post shortcode already archived by ReelMind")

    batch = commands.add_parser("extract", help="extract audio transcripts and keyframes from saved reels")
    batch.add_argument("--shortcode", help="extract a single reel by shortcode")
    batch.add_argument("--collection", help="filter pending reels by collection name")
    batch.add_argument("--days", type=int, help="only process reels saved in the last N days")
    batch.add_argument("--limit", type=int, default=10, help="maximum reels to process (default: 10)")
    batch.add_argument("--cookies", type=Path, help="optional Netscape-format cookie file for Instagram")
    batch.add_argument("--drive", action="store_true", help="also archive downloaded MP4s to Google Drive")
    batch.add_argument("--whisper-model", default="base", help="faster-whisper model size (default: base)")
    batch.add_argument("--max-frames", type=int, default=6, help="maximum keyframes per reel (default: 6)")
    batch.add_argument("--include-failed", action="store_true", help="retry previously failed reels")

    args = cli.parse_args(argv)
    linked_collections = os.environ.get("REELMIND_COLLECTIONS_FILE")
    collections_path = Path(linked_collections).expanduser() if linked_collections else None
    linked_exports = os.environ.get("REELMIND_EXPORTS_DIR")
    exports_dir = Path(linked_exports).expanduser() if linked_exports else None
    linked_evidence = os.environ.get("REELMIND_ANALYSIS_DIR")
    evidence_dir = Path(linked_evidence).expanduser() if linked_evidence else None
    if args.command == "benchmark":
        from src.benchmark import run
        run()
        return 0
    if args.command == "showcase":
        import uvicorn
        uvicorn.run("src.showcase:app", host="127.0.0.1", port=int(os.getenv("PORT", "8770")),
                    access_log=False)
        return 0
    if args.command == "scan":
        return scan_command(cli, args.exports, collections_path)
    if args.command == "dashboard":
        from src.dashboard import serve_dashboard

        try:
            serve_dashboard(RAW, MANIFEST.parent / "codex", args.port,
                            collections_path=collections_path, exports_dir=exports_dir,
                            evidence_dir=evidence_dir, lan=args.lan)
        except OSError:
            cli.error("Could not start the dashboard. Try another local port.")
        return 0
    if args.command == "mcp":
        try:
            from src.mcp_server import make_local_server
        except ModuleNotFoundError:
            cli.error("Install requirements-mcp.txt to run the local MCP server.")
        make_local_server(RAW, MANIFEST.parent / "codex", collections_path=collections_path,
                          exports_dir=exports_dir).run(transport="stdio")
        return 0
    if args.command == "extract":
        return extract_command(cli, args, collections_path=collections_path,
                               exports_dir=exports_dir, evidence_dir=evidence_dir)
    if args.command == "demo":
        try:
            from src.demo import run_demo
        except ModuleNotFoundError:
            cli.error("Install requirements-mcp.txt to run the local demo.")
        return asyncio.run(run_demo(interactive=args.interactive or sys.stdin.isatty()))
    return pilot_command(cli, args)


if __name__ == "__main__":
    raise SystemExit(main())
