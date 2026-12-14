"""An offline walkthrough that calls the real MCP tools with synthetic exports."""

import asyncio
import secrets
import shlex
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.provider import AccessToken

from src.mcp_server import SCOPE, make_server
from src.plugin_upload import import_uploads


HOST = "https://demo.reelmind.test"
RESOURCE = HOST + "/mcp"
REELS = {
    "DemoPython": "Python practice",
    "DemoRobot": "Robotics ideas",
    "DemoRecipe": "Quick recipes",
}


def demo_attachment(request):
    if request.url.path == "/demo-posts.json":
        rows = [{"timestamp": 1700000000, "label_values": [
            {"label": "URL", "href": f"https://www.instagram.com/reel/{reel_id}/"},
            {"label": "Caption", "value": "Binary search in Python" if reel_id == "DemoPython" else REELS[reel_id]},
        ]} for reel_id in REELS]
    elif request.url.path == "/demo-collections.json":
        rows = [{"label_values": [
            {"label": "Name", "value": name},
            {"title": "Media", "dict": [{"dict": [{"href": f"https://www.instagram.com/reel/{reel_id}/"}]}]},
        ]} for reel_id, name in REELS.items()]
    else:
        return httpx.Response(404)
    return httpx.Response(200, json=rows)


async def call(session, name, arguments=None):
    result = await session.call_tool(name, arguments or {})
    if result.isError:
        raise ValueError(" ".join(item.text for item in result.content if item.type == "text"))
    return result.structuredContent


async def walkthrough(session):
    import_result = await call(session, "import_saved_reels", {"files": [
        {"file_id": kind, "download_url": f"https://files.oaiusercontent.com/demo-{kind}.json"}
        for kind in ("posts", "collections")
    ]})
    print(f"Imported {import_result['new_posts']} example posts from two synthetic JSON exports.")
    matches = await call(session, "search_reels", {"query": "python"})
    reel_id = matches["items"][0]["reel_id"]
    print(f'Search for “python” found {reel_id} in “Python practice”.')

    recalled = await call(session, "recall_reel", {"query": "guess the number"})
    if not recalled["items"] or not recalled["items"][0]["evidence"]:
        raise ValueError("Synthetic recall failed.")
    print("Recovered the binary search example from an analogy and verified a caption was returned.")
    pack = await call(session, "get_reel_evidence", {"query": "binary search"})
    if not pack["items"] or pack["items"][0]["kind"] != "Caption":
        raise ValueError("Expected a caption from the synthetic export.")
    note = {"title": "Review", "body": "Practice binary search.", "reel_ids": [reel_id]}
    await call(session, "save_insight", note)
    notes = await call(session, "get_saved_insights")
    if not notes["items"][0]["sources"]:
        raise ValueError("Expected an insight with a source link.")
    print("Verified compact caption evidence and a saved note with its source.")
    created = await call(session, "create_collection", {"name": "Weekend Lab"})
    collection_id = created["collection"]["collection_id"]
    await call(session, "add_to_collection", {"collection_id": collection_id, "reel_id": reel_id})
    personal = await call(session, "list_collections", {"origin": "personal"})
    collection = personal["items"][0]
    print(f'Created “{collection["name"]}” (ID {collection_id}) and added {reel_id}. '
          f'It has {collection["reel_count"]} post.')


HELP = ("Commands: list, search WORDS, collections, create NAME, show COLLECTION_ID, "
        "add COLLECTION_ID REEL_ID, remove COLLECTION_ID REEL_ID, get REEL_ID, quit")


def show_result(result):
    if "items" in result:
        if not result["items"]:
            print("No matching results.")
        for item in result["items"]:
            if "origin" in item:
                count = item["reel_count"]
                unit = "post" if count == 1 else "posts"
                print(f'{item["collection_id"]}  {item["name"]} ({item["origin"]}, {count} {unit})')
            else:
                print(f'{item["reel_id"]}  {", ".join(item["collections"]) or "Unfiled"}')
    elif "collection" in result:
        item = result["collection"]
        action = "Created" if result["created"] else "Found"
        print(f'{action} “{item["name"]}” (ID {item["collection_id"]}).')
    elif "in_collection" in result:
        state = "in" if result["in_collection"] else "outside"
        print(f'{result["reel_id"]} is {state} collection {result["collection_id"]}.')
    elif result["reel"] is not None:
        item = result["reel"]
        print(item["url"])
        print(f'Collections: {", ".join(item["collections"]) or "Unfiled"}')
    else:
        print("No matching saved post.")


async def explore(session):
    print(HELP)
    while True:
        try:
            command = shlex.split(await asyncio.to_thread(input, "reelmind> "))
            match command:
                case ["quit"]:
                    return
                case ["help"]:
                    print(HELP)
                    continue
                case []:
                    continue
                case ["list"]:
                    tool, args = "list_saved_reels", {}
                case ["search", term, *rest]:
                    tool, args = "search_reels", {"query": " ".join([term, *rest])}
                case ["collections"]:
                    tool, args = "list_collections", {}
                case ["create", name, *rest]:
                    tool, args = "create_collection", {"name": " ".join([name, *rest])}
                case ["show", collection_id]:
                    tool, args = "list_saved_reels", {"collection_id": int(collection_id)}
                case ["get", reel_id]:
                    tool, args = "get_reel", {"reel_id": reel_id}
                case ["add" | "remove" as action, collection_id, reel_id]:
                    tool = "add_to_collection" if action == "add" else "remove_from_collection"
                    args = {"collection_id": int(collection_id), "reel_id": reel_id}
                case _:
                    print(HELP)
                    continue
            show_result(await call(session, tool, args))
        except EOFError:
            return
        except ValueError as exc:
            print(exc)


async def run_demo(interactive=False):
    credential = secrets.token_urlsafe(24)

    class DemoVerifier:
        async def verify_token(self, token):
            if secrets.compare_digest(token, credential):
                return AccessToken(token=token, client_id="local-demo", scopes=[SCOPE], resource=RESOURCE,
                                   subject="sample-account")
            return None

    with TemporaryDirectory(prefix="reelmind-demo-") as folder:
        uploads = partial(import_uploads, transport=httpx.MockTransport(demo_attachment))
        server = make_server(Path(folder), HOST + "/", RESOURCE, DemoVerifier(), load_uploads=uploads)
        app = server.streamable_http_app()
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                              headers={"Authorization": f"Bearer {credential}"}) as client,
            streamable_http_client(RESOURCE, http_client=client) as (receive, send, _),
            ClientSession(receive, send) as session,
        ):
            await session.initialize()
            await walkthrough(session)
            if interactive:
                await explore(session)
    return 0
