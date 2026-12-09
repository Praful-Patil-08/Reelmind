"""Import new dated Instagram exports from a synced folder."""

import hashlib
import json
import re

from src.parser import ExportError, scan_exports


EXPORT_DATE = re.compile(r"(?:^|-)(\d{4}-\d{2}-\d{2})(?:-|$)")
EXPORT_NAMES = ("saved_posts.json", "saved_collections.json")
EXPORT_LOCATIONS = ("", "your_instagram_activity/saved", "saved")


def snapshot_paths(folder):
    paths = []
    for name in EXPORT_NAMES:
        candidates = (folder / location / name for location in EXPORT_LOCATIONS)
        path = next((candidate for candidate in candidates if candidate.is_file()), None)
        if path is not None:
            paths.append(path)
    return paths


def snapshot_revision(paths):
    files = []
    for path in paths:
        stat = path.stat()
        files.append((str(path), stat.st_mtime_ns, stat.st_size))
    return hashlib.sha256(json.dumps(files).encode()).hexdigest()


def import_daily_exports(catalog, root):
    try:
        dated = []
        for entry in root.iterdir():
            date = EXPORT_DATE.search(entry.name)
            if date and entry.is_dir():
                dated.append((date[1], entry))
    except OSError:
        raise ExportError("The linked daily export folder is unavailable. Check its path and Drive sync.") from None

    imported = catalog.imported_export_revisions()
    counts = dict.fromkeys((
        "files_scanned", "collection_rows_in_upload", "duplicate_links_in_upload",
        "invalid_or_missing_links", "new_posts",
    ), 0)
    seen = set()
    available_files = 0
    unreadable = 0
    for _, folder in sorted(dated):
        try:
            paths = snapshot_paths(folder)
            if not paths:
                continue
            available_files += len(paths)
            key = hashlib.sha256(str(folder.absolute()).encode()).hexdigest()
            revision = snapshot_revision(paths)
            if imported.get(key) == revision:
                continue
            manifest = scan_exports(paths, include_captions=True)
            if snapshot_revision(paths) != revision:
                raise ExportError("An export changed while it was being read.")
        except (ExportError, OSError, RecursionError):
            unreadable += 1
            continue
        result = catalog.import_manifest(manifest, export_revision=(key, revision))
        if result is not None:
            seen.update(post["shortcode"] for post in manifest["posts"])
            for field in counts:
                counts[field] += result[field]

    if not available_files and not unreadable:
        problem = "No saved-post or saved-collection JSON was found in the dated export folders."
    elif unreadable:
        unit = "folder" if unreadable == 1 else "folders"
        problem = f"ReelMind will retry {unreadable} unreadable export {unit} on the next refresh."
    else:
        problem = None
    summary = {**counts, "unique_posts_in_upload": len(seen), "library_total": catalog.dashboard_overview()["posts"]}
    return summary, problem, available_files
