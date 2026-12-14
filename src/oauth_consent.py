"""Serve the first-party Supabase consent page with a per-response CSP nonce."""

import json
import os
from pathlib import Path
import re
from secrets import token_urlsafe
from urllib.parse import urlsplit

from starlette.responses import HTMLResponse


def consent_settings(issuer):
    key = os.environ.get("REELMIND_SUPABASE_PUBLISHABLE_KEY")
    if key is None:
        return None
    parsed = urlsplit(issuer)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.path.rstrip("/") != "/auth/v1" or parsed.query or parsed.fragment):
        raise ValueError("Set REELMIND_OAUTH_ISSUER to the Supabase HTTPS Auth URL.")
    if not re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", key):
        raise ValueError("Set REELMIND_SUPABASE_PUBLISHABLE_KEY to a Supabase publishable key.")
    callback = os.environ.get("REELMIND_OAUTH_CALLBACK_URL", "")
    redirect = urlsplit(callback)
    if (redirect.scheme != "https" or redirect.netloc != "chatgpt.com"
            or not re.fullmatch(r"/(?:connector_platform_oauth_redirect|connector/oauth/[A-Za-z0-9_-]+)", redirect.path)
            or redirect.query or redirect.fragment):
        raise ValueError("Set REELMIND_OAUTH_CALLBACK_URL to the exact ChatGPT redirect URL.")
    client_id = os.environ.get("REELMIND_OAUTH_CLIENT_ID", "")
    if client_id and not re.fullmatch(r"[0-9a-fA-F-]{36}", client_id):
        raise ValueError("Set REELMIND_OAUTH_CLIENT_ID to the Supabase OAuth client UUID.")
    return {"issuer": issuer.rstrip("/"), "origin": f"https://{parsed.netloc}", "key": key,
            "callback": callback, "clientId": client_id}


def register_consent(mcp, settings):
    folder = Path(__file__).parent
    template = (folder / "oauth_consent.html").read_text(encoding="utf-8")
    script = (folder / "oauth_consent.js").read_text(encoding="utf-8")

    @mcp.custom_route("/oauth/consent", methods=["GET"])
    async def consent_page(request):
        nonce = token_urlsafe(24)
        config = json.dumps(settings).replace("<", "\\u003c")
        body = template.replace("__NONCE__", nonce).replace("__CONFIG__", config).replace("__SCRIPT__", script)
        return HTMLResponse(body, headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                f"connect-src {settings['origin']}; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            ),
        })
