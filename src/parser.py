"""Read the two ReelMind export layouts and build a private video-candidate catalog."""

import json
import re
from collections import Counter
from urllib.parse import urlsplit


POST_PATH = re.compile(r"/(p|reel|reels|tv)/([A-Za-z0-9_-]+)/?")
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}


class ExportError(ValueError):
    """An input could not be read or did not match either supported layout."""


def default_exports(raw_dir, collections_path=None):
    posts = raw_dir / "saved_posts.json"
    sources = [posts] if posts.is_file() else []
    local_collections = raw_dir / "saved_collections.json"
    if collections_path is not None:
        sources.append(collections_path)
    elif local_collections.is_file():
        sources.append(local_collections)
    return sources


def normalize_url(href):
    """Return the shortcode and canonical URL for a direct Instagram post link."""
    if not isinstance(href, str):
        return None
    try:
        url = urlsplit(href.strip())
    except ValueError:
        return None
    if url.scheme not in {"http", "https"} or url.netloc.lower() not in INSTAGRAM_HOSTS:
        return None
    match = POST_PATH.fullmatch(url.path)
    if match is None:
        return None
    route, shortcode = match.groups()
    if route == "reels":
        route = "reel"
    return shortcode, f"https://www.instagram.com/{route}/{shortcode}/"


def object_list(value):
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ExportError("Expected a list of objects in the export.")
    return value


def is_post_link(field):
    return field.get("label") == "URL" or "href" in field


def read_export(path):
    try:
        with path.open(encoding="utf-8-sig") as source:
            data = json.load(source)
    except (OSError, ValueError) as exc:
        raise ExportError("Could not read an input as UTF-8 JSON.") from exc

    rows = [
        (row.get("timestamp"), object_list(row.get("label_values")))
        for row in object_list(data)
    ]
    fields = [field for _, labels in rows for field in labels]
    has_collections = any(
        field.get("title") == "Media" or field.get("label") == "Name" for field in fields
    )
    has_posts = any(is_post_link(field) for field in fields)
    if rows and has_collections == has_posts:
        raise ExportError("The input must use one supported saved-post or saved-collection layout.")
    return has_collections, rows


def caption_text(fields):
    captions = dict.fromkeys(
        field["value"].strip() for field in fields
        if field.get("label") == "Caption" and isinstance(field.get("value"), str) and field["value"].strip()
    )
    return "\n".join(captions)


def collection_links(fields, include_captions):
    for field in fields:
        if field.get("title") != "Media":
            continue
        for group in object_list(field.get("dict", [])):
            items = object_list(group.get("dict", []))
            links = [item["href"] for item in items if "href" in item]
            caption = caption_text(items) if include_captions else ""
            for link in links or [None]:
                yield link, caption


def scan_exports(paths, *, include_captions=False):
    posts = {}
    collections = []
    counts = Counter(
        files_scanned=0, saved_posts_rows=0, collection_rows=0,
        valid_links=0, invalid_links=0, duplicate_links=0,
    )

    for path in paths:
        is_collection_export, rows = read_export(path)
        counts["files_scanned"] += 1
        for timestamp, fields in rows:
            collection_id = None
            saved_timestamp = None
            if is_collection_export:
                counts["collection_rows"] += 1
                collection_id = len(collections) + 1
                names = (
                    field["value"] for field in fields
                    if field.get("label") == "Name" and isinstance(field.get("value"), str)
                )
                name = next(names, None)
                collection = {"id": collection_id, "name": name}
                if type(timestamp) is int:
                    collection["source_timestamp"] = timestamp
                collections.append(collection)
                links = collection_links(fields, include_captions)
            else:
                counts["saved_posts_rows"] += 1
                if type(timestamp) is int:
                    saved_timestamp = timestamp
                caption = caption_text(fields) if include_captions else ""
                links = [(field.get("href"), caption) for field in fields if is_post_link(field)] or [(None, "")]

            for href, caption in links:
                normalized = normalize_url(href)
                if normalized is None:
                    counts["invalid_links"] += 1
                    continue
                shortcode, url = normalized
                counts["valid_links"] += 1
                if shortcode in posts:
                    counts["duplicate_links"] += 1
                else:
                    posts[shortcode] = {
                        "shortcode": shortcode,
                        "url": url,
                        "saved_timestamp": None,
                        "collection_ids": [],
                    }

                post = posts[shortcode]
                if caption and not post.get("caption"):
                    post["caption"] = caption
                if post["saved_timestamp"] is None:
                    post["saved_timestamp"] = saved_timestamp
                if collection_id is not None and collection_id not in post["collection_ids"]:
                    post["collection_ids"].append(collection_id)

    routes = Counter(urlsplit(post["url"]).path.split("/")[1] for post in posts.values())
    counts["unique_posts"] = len(posts)
    return {
        "schema_version": 1,
        "summary": {**counts, "routes": dict(sorted(routes.items()))},
        "collections": collections,
        "posts": list(posts.values()),
    }
