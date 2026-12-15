# ReelMind

Find a saved idea from an incomplete memory. Try “tortoise and hare” to recover a linked-list algorithm, read its timestamped excerpt, and test your recall without opening a social feed.

## Try the synthetic demo

Use Python 3.12 with SQLite FTS5. The demo builds a temporary library of 16 hand-written examples. Feedback stays in the current browser tab. The demo uses offline keyword and concept retrieval.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-demo.txt
.venv/bin/python main.py showcase
```

Open [Recall](http://127.0.0.1:8770/). Try “Paas wali cab” and “Quantum entanglement” for a match and a missing topic. **Test yourself** hides the excerpt until you close the exercise. Session statistics count searches and explicit confirmations, with time measured from submission.

For a Docker host, build the root Dockerfile and set the service health path to `/healthz`. The image accepts `PORT` (8770 by default). The container exposes the synthetic app only. Every restart rebuilds its sample index.

```sh
docker build -t reelmind-demo .
docker run --rm -p 127.0.0.1:8770:8770 reelmind-demo
```

[Architecture, benchmark and interview guide](docs/RECALL.md)

## Search a private library

Search from the main bar to open Observatory. Choose a reel to ask about it. **Analyze all** queues up to 240 results on the private dashboard. Pause holds waiting reels and lets current work finish. Opening a queued reel moves it up. Only process media you have permission to use.

See the [batch and plugin guide](docs/BATCH_AND_PLUGIN.md) for local MP4 processing, benchmarks, private evidence transfer, and deployment steps. For the authenticated container use `Dockerfile.mcp`. The default Dockerfile runs the synthetic showcase.

To enable offline dense retrieval, install the optional dependencies and fetch the quantized multilingual MiniLM model once. Use the project root for these commands. Set the same absolute model directory for each client process. The first query indexes the library, so allow extra time for a large catalog.

```sh
.venv/bin/python -m pip install -r requirements-embeddings.txt
.venv/bin/python -c 'from huggingface_hub import snapshot_download; snapshot_download("Xenova/paraphrase-multilingual-MiniLM-L12-v2",allow_patterns=["tokenizer.json","onnx/model_quantized.onnx"],local_dir=".venv/reelmind-encoder")'
export REELMIND_ENCODER="$PWD/.venv/reelmind-encoder"
.venv/bin/python main.py benchmark
```

The local dashboard exposes aggregate counters at [metrics](http://127.0.0.1:8765/api/metrics). The latest 500 Recall requests contribute ranking latency percentiles and cache counts. Agent response states count since startup. Ratings and latest job states persist.

## Open the dashboard

Run `python3 main.py dashboard`, then open [ReelMind on your Mac](http://127.0.0.1:8765). It imports `data/raw/saved_posts.json` and `data/raw/saved_collections.json` when they are present. Use **Refresh exports** after dropping in a fresh copy. The dashboard shares the local Codex catalog and runs entirely on your Mac.

### Host the standalone website

Use `Dockerfile.web` for a separate HTTPS web service. In Supabase Auth, enable email sign-up and confirmation, and allow the exact web origin plus `/account` as a redirect URL. Keep the existing Site URL if the project already serves another client that depends on it. Configure SMTP for public sign-ups. [Supabase production setup](https://supabase.com/docs/guides/deployment/going-into-prod)

Set these variables on the web service.

| Variable | Value |
|---|---|
| `REELMIND_WEB_URL` | The public HTTPS origin serving Curiosity, with no path |
| `REELMIND_SUPABASE_URL` | The Supabase project HTTPS origin, with no `/auth/v1` suffix |
| `REELMIND_SUPABASE_PUBLISHABLE_KEY` | The project's publishable key |
| `REELMIND_WEB_DATA_DIR` | `/library`, where the service mounts persistent storage |

Use `/healthz` for the web service's HTTP health check. The hosted dashboard uses a separate catalog for each Supabase account. Users import JSON from **Account**, then upload an MP4 they have permission to use from its reel in **Observatory**. The first audio analysis can download a Whisper model into the disk's model cache. Sessions live in the web process, so users sign in again after a restart. Theme, saved chats, and room settings in browser storage stay with that browser.

#### Enable Google Drive sync and server-side reel downloads

Enable the Google Drive API and Google Picker API in one Google Cloud project. Create a **Web application** OAuth client and register the exact URL `https://your-web-origin/account/drive/callback` and the web origin. Configure the Picker API key for that website and the Google Picker iframe at `https://docs.google.com/*`. [Google OAuth web setup](https://developers.google.com/identity/protocols/oauth2/web-server) · [Picker API key setup](https://developers.google.com/workspace/drive/picker/guides/web-picker)

Set `REELMIND_GOOGLE_CLIENT_ID`, `REELMIND_GOOGLE_CLIENT_SECRET`, `REELMIND_GOOGLE_PICKER_KEY`, and `REELMIND_GOOGLE_PROJECT_NUMBER` on the web service. Generate a Fernet key with `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'` and store it as the private `REELMIND_DRIVE_TOKEN_KEY` environment variable. Keep the same key across deployments so existing Drive connections remain readable.

With Drive configured, users connect from **Account** and pick up to two Saved JSON files. ReelMind checks their Drive versions periodically and downloads changed files only. Update the selected files in place. If an export process creates new files, users select those files again. Disconnecting stops sync and retains the reels already imported.

Set `REELMIND_FETCH_PUBLIC_REELS=1` to let **Analyze reel** try downloading the saved Instagram URL on the server. The server uses no Instagram session cookies. If a reel cannot be downloaded from the host, the user can upload an MP4 they have permission to use. Saving or syncing a JSON export does not enqueue the entire library for video analysis.

Before opening sign-up publicly, test confirmation email delivery, upload and duplicate import, retrieval and evidence isolation under two accounts, one real audio clip, and catalog persistence across a restart. Add a public privacy notice and an account/data deletion path before accepting general sign-ups. [Render persistent storage](https://render.com/docs/disks)

**Curiosity.** is the home page. The bookshelf opens Archive, the monitor opens Observatory, and the desk opens Ideas. The bottom composer follows you and works within the current page. In Ideas, try `Save a note: …` or `Summarize my notes about AI agents`. Return to the room to switch sections. [Design notes](docs/DESIGN.md)

The Observatory backend reads evidence from `data/processed/evidence/<shortcode>/analysis.json` and its companion frame by default. Set `REELMIND_ANALYSIS_DIR` when starting the server to point to a different private worker output folder, such as a mounted Colab `pilot-output` folder. The dashboard displays analysis when a worker has published it. A reel with no report is marked **Analysis needed**. Observatory prompt answers currently rank and show saved transcript and on-screen excerpts with sources and times.

Try **Give me how I can learn AI agents**, **What did I save last month?**, or **Create a collection called Watch Later**. ReelMind extracts the topic from everyday questions and prioritizes tutorial cues for learning requests. Results are grounded in indexed captions, collection names, and post IDs. Select **Open in Instagram** to watch the original post or use the folder button to curate your results. With a Gemini key configured, the dashboard can send saved material to Gemini for search filtering and Ask Me. Set `GEMINI_API_KEY=""` in the process environment for local-only answers.

After a search, choose **Build a learning roadmap** or ask **Based on those reels, what should I learn first?** ReelMind keeps the current search and filters, then selects caption-backed steps with a practice task and an Instagram source for each step. The roadmap uses the saved captions as evidence.

### Read your updated collections export from Google Drive

If Drive creates a new dated folder each day, copy the **parent folder** path in Finder with **Option + Command + C**. Start the dashboard with that path.

```sh
REELMIND_EXPORTS_DIR="/path/to/folder containing the daily exports" python3 main.py dashboard
```

ReelMind looks for unpacked dated subfolders with a date like `2026-12-08` in the name. It reads `saved_posts.json` and `saved_collections.json` at the export root, in `saved/`, or in `your_instagram_activity/saved/`. Each unchanged export is skipped after its first successful import. New shortcodes and new collection memberships merge into the existing catalog. Only reels with new searchable data get reindexed. The dashboard checks on startup and during use, with at most one automatic folder check every 30 seconds. **Refresh exports** checks immediately. Daily folder mode takes precedence over the single-file setting in the dashboard.

For a single file that stays at the same path, use this setup.

1. In Finder, navigate to your daily `saved_collections.json` in Google Drive. Select the file and press **Option + Command + C** to copy its pathname. Drive for desktop can stream this file from the cloud. [Google Drive streaming](https://support.google.com/drive/answer/13401938)
2. Restart the dashboard with the copied path inside the quotes.

   ```sh
   REELMIND_COLLECTIONS_FILE="/path/to/saved_collections.json" python3 main.py dashboard
   ```

ReelMind reads the linked file at startup and checks it when you open the dashboard, browse, or search. **Refresh exports** reloads it on demand. Keep the daily export at the same Drive path. The original exports stay untouched. Updates merge into the SQLite catalog, so deletions in the export do not remove saved history. If Drive is offline or the JSON is temporarily unreadable, the last valid catalog stays available.

## Use ReelMind in Codex

Use the local stdio server to run the same library tools in the Codex CLI or IDE extension. Codex launches ReelMind as a subprocess and sends tool calls directly. The local server reads the source exports when you ask it to import. You can pass the same `REELMIND_EXPORTS_DIR` or `REELMIND_COLLECTIONS_FILE` setting to that subprocess. It stores the resulting catalog under `data/processed/codex/`. ReelMind makes zero paid API calls, and model messages use your existing Codex plan.

With `requirements-mcp.txt` installed in `.venv`, add this to the workspace's `.codex/config.toml`, substituting the absolute paths for your checkout. The CLI and IDE extension share these settings. Open the trusted ReelMind workspace in a new Codex chat after configuring it.

```toml
[mcp_servers.reelmind]
command = "/path/to/reelMind/.venv/bin/python"
args = ["/path/to/reelMind/main.py", "mcp"]
```

Try asking Codex “Use ReelMind to import my local saved posts and tell me only the totals” or “List my ReelMind collections and show their post counts.” Use `codex mcp get reelmind` from the project directory to confirm registration. [Codex MCP setup](https://developers.openai.com/codex/mcp)

## Try the local MCP demo

With the MCP dependencies installed, run this from the project folder.

```sh
.venv/bin/python main.py demo
```

The demo imports three sample posts, searches for Python, recalls binary search from an analogy, and creates a collection using the same MCP tools that ChatGPT calls. In a terminal you can continue with `collections`, `search robotics`, or `create Watch Later`. It uses a temporary catalog and synthetic exports, with all tool calls kept in the same process. `--interactive` enables the prompt when input is piped.

## Connect the ChatGPT plugin

Use `recall_reel` for ranked evidence and `record_feedback` for explicit votes (1, −1, 0 to reset). Search cursors are ranked offsets. Listing cursors are record IDs. The MCP server exposes import, list, search, and post lookup tools alongside `list_collections`, `create_collection`, `add_to_collection`, and `remove_from_collection`. Use Python 3.11 or later with SQLite FTS5. Install the MCP dependencies with `python -m pip install -r requirements-mcp.txt`.

1. Set up an OAuth provider compatible with the [ChatGPT plugin authorization flow](https://developers.openai.com/plugins/build/auth). The provider must support authorization code with S256 PKCE and issue RS256 JWT access tokens. Configure the API audience to match the public MCP URL exactly. Include `reelmind:library` in the access token's space-delimited `scope` claim for authorized users. Use the issuer URL from the provider's metadata and the corresponding HTTPS JWKS URL.
2. Run the server behind your HTTPS host or through a [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) if your workspace supports it. The host must forward `/mcp` and `/.well-known/oauth-protected-resource/mcp` to ReelMind.

   ```sh
   export REELMIND_MCP_URL=https://reelmind.example.com/mcp
   export REELMIND_OAUTH_ISSUER=https://auth.example.com/
   export REELMIND_JWKS_URL=https://auth.example.com/.well-known/jwks.json
   python -m src.mcp_server
   ```

   The server listens on `127.0.0.1:8000` by default. On a hosted service, set `REELMIND_BIND_HOST=0.0.0.0` and use the platform's `PORT`. Point `REELMIND_CATALOG_DIR` at a private persistent volume for hosted use. The local default is `data/processed/mcp/`.
3. In ChatGPT, use **Plugins → Add custom MCP server**. Select your HTTPS endpoint or tunnel and configure OAuth. Register the exact redirect URI shown by ChatGPT with your identity provider. See [Add custom MCP server](https://developers.openai.com/api/docs/guides/custom-mcp-server).
4. Attach `saved_posts.json`, `saved_collections.json`, or both, and ask ChatGPT to import them into ReelMind. Each file can be up to 25 MiB. Then try “List the saved posts in my Python collection” or “Show posts saved after 2025-01-01.”

Imports merge by shortcode. Reuploading the same exports preserves the previous records and memberships. Search matches collection names and shortcodes. Date filters use UTC, with an inclusive start and an exclusive end. Results contain source links and up to 20 named collections per post, plus the membership count.

Create and edit personal collections inside ReelMind. Imported collections keep their original memberships. To distinguish collections with the same name, use their IDs from `list_collections`. Removing a membership keeps the post available in the saved library.

The server keeps a separate SQLite file per verified OAuth subject, stages raw uploads temporarily, and omits signed file URLs from logs. Attachment downloads accept `files.oaiusercontent.com` by default. If your ChatGPT connection provides a different verified OpenAI file hostname, allow it explicitly with the comma-separated `REELMIND_FILE_HOSTS` setting.

Install the test dependencies with `python -m pip install numpy -r requirements-mcp.txt -r requirements-demo.txt` and run `GEMINI_API_KEY="" python -m unittest discover -s tests`. The tests exercise authenticated MCP calls and simulate the ChatGPT attachment transfer.

## Scan your exports

From the project directory, run this with Python 3.10 or later. The scanner uses the standard library.

```sh
python3 main.py scan
```

The command reads `data/raw/saved_posts.json` and `data/raw/saved_collections.json` when present. You can also pass one or more export paths explicitly.

```sh
python3 main.py scan path/to/export.json
```

The scanner detects the two export layouts by their fields. It accepts direct Instagram post URLs, strips tracking parameters, and combines repeated links using the case-sensitive shortcode. The first valid URL for a shortcode is kept. Every collection gets its own ID within the scan, so memberships are preserved when names repeat. The URL breakdown describes the link routes. The download command checks media type and availability.

The terminal reports aggregate counts. The manifest in `data/processed/reel_manifest.json` contains private links, saved-post timestamps, and collection memberships. Each successful scan replaces the manifest. An unreadable or unsupported input leaves any existing manifest in place.

## Explore and test

After scanning, open `notebooks/01_data_ingestion.ipynb` in a Jupyter environment with Pandas installed to see the totals and URL route counts.

```sh
python3 -m unittest discover -s tests
```

The tests use synthetic exports and media. Keep raw exports, the generated manifest, and working notebooks local. They are covered by `.gitignore`. The blank Colab pilot template is the exception. Check that `git rev-parse --show-toplevel` points to the intended repository before staging files.

## Analyze one saved reel in Colab

1. Pick a saved reel and place one video you are authorized to process under **My Drive → ReelMind → pilot-input**. The clip can be up to 3 minutes and 150 MiB.
2. In [Colab](https://colab.research.google.com/), choose **File → Upload notebook** and open [the pilot notebook](notebooks/colab_reel_pilot.ipynb). Click **Connect** to start Colab's hosted runtime. Run **Connect Drive** and **Extract one frame**, then paste the Instagram reel link or shortcode when prompted.
3. When the frame appears, run **Extract text**. Check `frame.jpg` and `analysis.json` under **ReelMind → pilot-output → your shortcode** in Drive. Compare the transcript and frame text with the reel.

The notebook runs FFmpeg, Tesseract and faster-whisper on the Colab CPU. It uses a temporary copy for processing and saves the selected frame and report in Drive. The shortcode in the report identifies the catalog entry for a future import.

## Archive one reel and fetch it back

1. Ensure `ffmpeg` and `ffprobe` are on your `PATH`. On macOS with Homebrew, install them with `brew install ffmpeg` if needed.
2. Create a local environment and install the pilot dependencies.

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   ```

3. Enable the Google Drive API in your Google Cloud project and create an OAuth client of type **Desktop app**. If your external app is in Testing, add your Google account as a test user. Save the client JSON as `data/private/google_client.json`. ReelMind keeps its sign-in token in the same ignored directory and requests access to the files it creates or is granted access to. [Google Drive Python quickstart](https://developers.google.com/workspace/drive/api/quickstart/python), [Drive OAuth scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)
4. Pick a single post you are authorized to download from the export. Replace `YOUR_SHORTCODE` with the segment after `/reel/` or `/p/` in its URL.

   ```sh
   python main.py scan
   python main.py download --shortcode YOUR_SHORTCODE
   python main.py extract-audio --shortcode YOUR_SHORTCODE
   ```

The first download opens Google sign-in in your browser. ReelMind verifies the MP4 and its audio locally, uploads it to **ReelMind Archive** in Drive, and checks the size and checksum before deleting the local MP4. An interrupted upload can be retried with the same shortcode. ReelMind uses the Drive ID recorded in its local SQLite catalog under `data/processed/pilot/`. Audio extraction fetches the archived file by that ID, verifies its checksum, and saves an `.m4a` under `data/processed/pilot/audio/`.

For the pilot, choose a single-video post with audio. If Instagram requires normal sign-in, `download` accepts `--cookies PATH` for a Netscape-format cookie file from your own session. Keep that file private, for example under `data/private/`. If Instagram reports rate limiting, wait before retrying. If Drive sign-in expires, move `data/private/google_token.json` aside locally and run the command again to sign in.
