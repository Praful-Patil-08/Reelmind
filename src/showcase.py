"""Isolated ASGI demo. Only synthetic data and a fixed set of assets are reachable."""

import json
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from src.catalog import CatalogError, local_catalog
from src.recall import recall
from src.sample_library import seed


@asynccontextmanager
async def lifespan(app):
    with TemporaryDirectory(prefix="reelmind-sample-") as root:
        app.state.catalog = local_catalog(Path(root))
        seed(app.state.catalog)
        app.state.buckets = OrderedDict()
        yield


def allowed(buckets, key):
    now = monotonic()
    previous, tokens = buckets.pop(key, (now, 20))
    tokens = min(20, tokens + (now - previous))
    buckets[key] = (now, max(0, tokens - 1) if tokens >= 1 else tokens)
    if len(buckets) > 2048:
        buckets.popitem(last=False)
    return tokens >= 1


async def lookup(request):
    if not allowed(request.app.state.buckets, request.client.host if request.client else "shared"):
        return JSONResponse({"error": "Too many searches. Try again shortly."}, 429)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 4096:
            return JSONResponse({"error": "Query too large."}, 413)
        raw.extend(chunk)
    try:
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError
        result = await run_in_threadpool(recall, request.app.state.catalog, body.get("query"), limit=8)
    except (CatalogError, ValueError, RecursionError):
        return JSONResponse({"error": "Enter a question of up to 512 characters."}, 400)
    for item in result["items"]:
        item.pop("url", None)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


async def health(request):
    return JSONResponse({"status": "ready", "demo": True})


def asset(name):
    async def serve(request):
        return FileResponse(Path(__file__).with_name("dashboard_web") / name,
                            headers={"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
                                     "X-Content-Type-Options": "nosniff"})
    return serve


app = Starlette(lifespan=lifespan, routes=[
    Route("/", asset("recall.html")),
    Route("/healthz", health),
    Route("/api/recall", lookup, methods=["POST"]),
    *[Route("/assets/" + name, asset(name)) for name in ("recall.css", "recall.js", "study-common.js")],
])
