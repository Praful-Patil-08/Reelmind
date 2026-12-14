"""Stream authorized ChatGPT file references into the existing export parser."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from src.parser import scan_exports


MAX_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_FILE_HOSTS = frozenset({"files.oaiusercontent.com"})


class UploadError(ValueError):
    pass


def fetch_export(client, url, path, allowed_hosts, *, max_bytes=None):
    cap = MAX_FILE_BYTES if max_bytes is None else max_bytes
    target = httpx.URL(url)
    for _ in range(4):
        if (target.scheme != "https" or target.host not in allowed_hosts or target.userinfo
                or target.port not in (None, 443)):
            raise UploadError("Select a JSON attachment from ChatGPT for this import.")
        with client.stream("GET", target, follow_redirects=False) as response:
            if response.is_redirect and "location" in response.headers:
                target = target.join(response.headers["location"])
                continue
            if response.status_code in (401, 403, 404, 410):
                raise UploadError("The file link is unavailable or expired. Attach the export again.")
            response.raise_for_status()
            length = response.headers.get("content-length", "")
            if length.isascii() and length.isdecimal() and int(length) > cap:
                raise UploadError(f"Each JSON export must be {cap // (1024 * 1024)} MiB or smaller.")

            size = 0
            digest = hashlib.sha256()
            with path.open("xb") as destination:
                for chunk in response.iter_bytes(chunk_size=64 * 1024):
                    size += len(chunk)
                    if size > cap:
                        raise UploadError(f"Each JSON export must be {cap // (1024 * 1024)} MiB or smaller.")
                    destination.write(chunk)
                    digest.update(chunk)
            return digest.digest()
    raise UploadError("The file link redirected too many times. Attach the export again.")


def import_uploads(files, allowed_hosts, *, transport=None):
    try:
        with TemporaryDirectory(prefix="reelmind-import-") as directory, httpx.Client(
            timeout=20, trust_env=False, transport=transport,
        ) as client:
            paths = []
            seen = set()
            for index, file in enumerate(files):
                path = Path(directory) / f"{index}.json"
                fingerprint = fetch_export(client, file["download_url"], path, allowed_hosts)
                if fingerprint not in seen:
                    paths.append(path)
                    seen.add(fingerprint)
            return scan_exports(paths, include_captions=True)
    except (httpx.HTTPError, httpx.InvalidURL):
        raise UploadError("The file could not be downloaded. Attach the export again.") from None
    except RecursionError:
        raise UploadError("The file is nested too deeply to be an Instagram export.") from None
