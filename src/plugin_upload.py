"""Stream authorized ChatGPT file references into the existing export parser."""

import hashlib
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from src.parser import scan_exports


MAX_FILE_BYTES = 25 * 1024 * 1024
CHATGPT_STORAGE_HOSTS = {
    "sdmntpr*.oaiusercontent.com": re.compile(r"sdmntpr[a-z0-9-]*\.oaiusercontent\.com"),
    "oaisdmntpr*.blob.core.windows.net": re.compile(r"oaisdmntpr[a-z0-9]{0,14}\.blob\.core\.windows\.net"),
}
DEFAULT_FILE_HOSTS = frozenset({"files.oaiusercontent.com", "files.openai.com", *CHATGPT_STORAGE_HOSTS})


class UploadError(ValueError):
    pass


def check_download_url(target, allowed_hosts, *, redirected):
    if (target.scheme != "https" or not target.host or target.userinfo
            or target.port not in (None, 443) or target.fragment):
        raise UploadError(
            "ChatGPT did not provide a usable attachment link. Attach the JSON again in ChatGPT on the web."
            if not redirected else "The attachment redirected to an invalid download URL."
        )
    if target.host in allowed_hosts:
        return
    for host_family, pattern in CHATGPT_STORAGE_HOSTS.items():
        if host_family in allowed_hosts and pattern.fullmatch(target.host):
            return
    raise UploadError(
        "The attachment redirected to an unrecognized download host."
        if redirected else "ChatGPT provided an attachment link on an unrecognized download host."
    )


def fetch_export(client, url, path, allowed_hosts, *, max_bytes=None):
    cap = MAX_FILE_BYTES if max_bytes is None else max_bytes
    target = httpx.URL(url)
    for hop in range(4):
        check_download_url(target, allowed_hosts, redirected=hop > 0)
        with client.stream("GET", target, follow_redirects=False, headers={"Accept-Encoding": "identity"}) as response:
            if response.has_redirect_location:
                target = target.join(response.headers["location"])
                continue
            if response.status_code in (401, 403, 404, 410):
                raise UploadError("The file link is unavailable or expired. Attach the export again.")
            response.raise_for_status()
            if response.status_code != 200 or response.headers.get("content-encoding", "identity").lower() != "identity":
                raise UploadError("ChatGPT did not return a complete, uncompressed file. Attach the export again.")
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
                if not file["file_id"].strip():
                    raise UploadError("ChatGPT did not identify the attachment. Attach the JSON again in ChatGPT on the web.")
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
