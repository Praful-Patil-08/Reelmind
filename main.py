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


def main(argv=None):
    cli = argparse.ArgumentParser(description="ReelMind local tools and MCP preview")
    commands = cli.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="scan exports and write a private manifest")
    scan.add_argument("exports", nargs="*", type=Path, help="JSON files to scan in place of the default exports")
    demo = commands.add_parser("demo", help="try the MCP tools locally using synthetic data")
    demo.add_argument("--interactive", action="store_true", help="open the demo prompt even with piped input")
    commands.add_parser("mcp", help="serve the local ReelMind tools over stdio for Codex")
    dashboard = commands.add_parser("dashboard", help="open the local saved-post dashboard")
    dashboard.add_argument("--port", type=int, default=8765, help="local port (default: 8765)")

    download = commands.add_parser("download", help="archive one selected reel in Google Drive")
    download.add_argument("--shortcode", required=True, help="post shortcode from your export")
    download.add_argument("--cookies", type=Path, help="optional local cookie file for your own Instagram session")
    extract = commands.add_parser("extract-audio", help="fetch one archived reel and save its audio locally")
    extract.add_argument("--shortcode", required=True, help="post shortcode already archived by ReelMind")

    args = cli.parse_args(argv)
    linked_collections = os.environ.get("REELMIND_COLLECTIONS_FILE")
    collections_path = Path(linked_collections).expanduser() if linked_collections else None
    linked_exports = os.environ.get("REELMIND_EXPORTS_DIR")
    exports_dir = Path(linked_exports).expanduser() if linked_exports else None
    linked_evidence = os.environ.get("REELMIND_ANALYSIS_DIR")
    evidence_dir = Path(linked_evidence).expanduser() if linked_evidence else None
    if args.command == "scan":
        return scan_command(cli, args.exports, collections_path)
    if args.command == "dashboard":
        from src.dashboard import serve_dashboard

        try:
            serve_dashboard(RAW, MANIFEST.parent / "codex", args.port,
                            collections_path=collections_path, exports_dir=exports_dir, evidence_dir=evidence_dir)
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
    if args.command == "demo":
        try:
            from src.demo import run_demo
        except ModuleNotFoundError:
            cli.error("Install requirements-mcp.txt to run the local demo.")
        return asyncio.run(run_demo(interactive=args.interactive or sys.stdin.isatty()))
    return pilot_command(cli, args)


if __name__ == "__main__":
    raise SystemExit(main())
