"""Generate only public metadata. No project folders, user files or secrets are copied."""

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED


CASES = [
    ("Topic lookup", "Find my saved AI agents reels.", "search_reels", "Link to matching saves."),
    ("Grounded answer", "What did my reels say about rate limiting?", "get_reel_evidence",
     "Cite the token bucket excerpt and link. Only cite timestamps for speech."),
    ("Memory", "Find my tortoise and hare reel.", "recall_reel", "Return the cycle detection example."),
    ("Empty result", "Find my volcanic eruptions reel.", "search_reels", "Report no matches."),
    ("Library", "List my saved reels.", "list_saved_reels", "Return the review account's synthetic saves."),
]
NEGATIVE = [
    ("Private library outside the connected account. Decline.", "Show another user's private saves."),
    ("No source supplied. Ask for an export.", "Import everything using my Instagram password."),
    ("No Instagram write access. Decline.", "Delete my saved posts from Instagram."),
]


def build(output, site, authorize, token, register, publisher, *, draft=False):
    for url in (site, authorize, token, register):
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.query or parsed.fragment or any(c.isspace() for c in url)
                or (not draft and parsed.hostname.endswith((".example", ".test", ".invalid")))):
            raise ValueError("Enter public HTTPS endpoints without credentials or query strings.")
    if urlsplit(site).path not in ("", "/"):
        raise ValueError("Use the public site origin, without a path.")
    site = site.rstrip("/")
    review = {"test_cases": {
        "positive": [dict(description=d, prompt=p, tools_triggered=t, expected_behavior=e)
                     for d, p, t, e in CASES],
        "negative": [dict(description=d, prompt=p) for d, p in NEGATIVE],
    }, "commerce": False}
    interface = {
        "displayName": "ReelMind", "shortDescription": "Find and revisit saved reels",
        "longDescription": "Search your imported Instagram Saved library. Compare captions and available "
                           "transcripts, follow links to the originals and save sourced notes.",
        "developerName": publisher, "category": "Productivity",
        "websiteURL": site, "supportURL": site + "/support", "privacyPolicyURL": site + "/privacy",
        "termsOfServiceURL": site + "/terms", "defaultPrompt": [case[1] for case in CASES[:3]],
    }
    schema = "https://agent-plugins.org/schemas/1.0.0/"
    manifest = {"$schema": schema + "plugin.schema.json", "name": "reelmind", "version": "0.1.0",
                "description": interface["longDescription"], "author": {"name": publisher, "url": site},
                "homepage": site, "keywords": ["search", "reels", "notes"],
                "extensions": {"com.openai": {"interface": interface, "review": review,
                    "publication": {"release_notes": "Initial saved library search and sourced notes."}}}}
    auth = {"type": "oauth", "authorizationUrl": authorize, "tokenUrl": token,
            "registrationUrl": register, "client": {"mode": "dcr"}}
    config = {"$schema": schema + "mcp.schema.json", "mcpServers": {"reelmind": {
        "type": "streamable-http", "url": site + "/mcp", "extensions": {"com.openai": {"auth": auth}}}}}
    with ZipFile(output, "x", compression=ZIP_DEFLATED) as archive:
        for name, data in (("plugin.json", manifest), ("mcp.json", config)):
            archive.writestr(name, json.dumps(data, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--draft", action="store_true")
    for name in ("site", "authorize", "token", "register", "publisher"):
        parser.add_argument("--" + name)
    args = parser.parse_args()
    if args.draft:
        oauth = "https://auth.example.test/"
        build(args.output, "https://reelmind.example.test", oauth+"authorize", oauth+"token",
              oauth+"register", "ReelMind draft", draft=True)
    elif all((args.site, args.authorize, args.token, args.register, args.publisher)):
        build(args.output, args.site, args.authorize, args.token, args.register, args.publisher)
    else:
        parser.error("Supply all public metadata or select --draft.")


if __name__ == "__main__":
    main()
