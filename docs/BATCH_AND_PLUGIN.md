# ReelMind batch processing and ChatGPT

## Try it locally

Use Python 3.12 with SQLite FTS5. All example IDs below are synthetic. Keep the dashboard on loopback. Only use media you are authorized to process.

```sh
.venv/bin/python -m pip install numpy faster-whisper -r requirements-mcp.txt -r requirements-demo.txt
.venv/bin/python main.py demo
.venv/bin/python main.py benchmark
.venv/bin/python -m src.batch_benchmark
GEMINI_API_KEY="" .venv/bin/python -m unittest discover -s tests
```

Install FFmpeg including ffprobe, and Tesseract for local video analysis. The first speech job may download the Whisper model. The MCP container needs neither. The demo uses temporary fixtures and simulated attachment delivery.

1. Place your existing Instagram Saved JSON exports in the usual local import location. Leave the originals unchanged. Name each authorized MP4 after the shortcode in its Instagram URL, for example `Clip7.mp4`. Put them in a separate private folder.
2. Launch with `REELMIND_MEDIA_DIR=/absolute/path/to/clips REELMIND_WORKERS=1 .venv/bin/python main.py dashboard`. This selects local files exclusively. If you omit the folder, the existing dashboard downloader requires yt-dlp and network access. Check for previously unfinished jobs before switching modes because the worker resumes them on startup.
3. Open [Curiosity](http://127.0.0.1:8765/), search a topic, open the Observatory stack and choose a reel. **Analyze all** queues the current set. A direct command such as “Analyze all these reels” also starts work. Pause stops new queued claims. Active jobs finish. Resume restores waiting work. Questions can use available excerpts while other reels finish.
4. For a real baseline, use authorized clips across short, long, silent, spoken and text-heavy cases. Compare one versus two workers with identical inputs and separate clean test catalogs. Use [aggregate metrics](http://127.0.0.1:8765/api/metrics) to compare stage p50 and p95 and reuse counts. Record batch wall time, failure rate and peak memory separately. Stage timings overlap. The endpoint covers the latest 500 returned extraction results in this process and excludes exceptions. Do not put identifiers in a benchmark report.

## Reproduce the speech experiment

On macOS with a built-in voice and Whisper base weights already cached, run the following command. The benchmark creates 63 short narrated clips in a temporary folder, then measures each worker configuration on a fresh index. It enables offline mode for model loading. Fixture generation is excluded. It never reads saved exports.

```sh
.venv/bin/python -m src.speech_benchmark --count 63 --compare
```

One local run with the base model produced the following measurements. All 63 clips completed in both trials, none reused cached analysis, and all transcripts contained the expected word “source”.

| Workers | Batch wall time | Median speech stage | Median per clip | p95 per clip |
| --- | ---: | ---: | ---: | ---: |
| 1 | 98.65 s | 1.443 s | 1.509 s | 2.380 s |
| 2 | 62.62 s | 1.849 s | 1.910 s | 2.292 s |

The two-worker run took 36.5% less wall time. The median individual clip took longer as both workers shared the inference lock. This is the throughput versus latency tradeoff to discuss in an interview. The runs included background activity, so a controlled repeat is needed to isolate the worker effect. No Instagram network time is included.

The generated sentences vary by number. The video is a moving test pattern, so OCR timing measures the recognition attempt. The source-word count checks for one expected spoken word. It cannot measure transcript or OCR accuracy. The one-worker trial runs first and includes initial library imports. Cache warmth and other work on the machine can affect either run. Repeat in both orders under controlled load before drawing performance conclusions.

## What runs where

```mermaid
flowchart LR
  S[Main search] --> O[Observatory snapshot]
  O -->|Analyze all| Q[SQLite queue]
  Q --> W[One or two workers]
  W --> A[Shared Whisper]
  W --> V[FFmpeg and OCR]
  A --> L[Local index and reports]
  V --> L
  L -->|Selected text export| T[User attachment]
  J[Instagram Saved JSON] --> M[Authenticated MCP]
  T --> M
  M --> C[Account catalog]
  C --> R[BM25 and concept ranking]
  R --> E[Diverse excerpts with links]
  E --> G[ChatGPT]
```

The local queue holds up to 256 unfinished jobs. A batch accepts 240 distinct IDs at most. Atomic claims and an exclusive worker lock coordinate a single host. Short captions are processed first. Select a waiting reel to raise its priority. Interrupted jobs recover on restart. Some transient errors retry up to three attempts. Partial evidence remains available for retry. Pause applies to the reel across overlapping searches.

At most two clips run at once on hosts reporting four or more logical CPUs. Lower the cap with `REELMIND_WORKERS=1`. Each active video can overlap visual processing and speech decoding. Speech inference is serialized and uses a two-thread int8 model. Up to three sampled frames are processed with duplicate JPEGs skipped. Local processing limits clips to ten minutes. Sampling can miss short-lived text and the current speech prompt favors English and Hinglish.

Complete reports skip the entire job. Identical media within a running worker can reuse results via SHA-256, catalog path, model and sampling settings. The cache holds up to 64 bounded results in memory. Reuse requires obtaining the bytes first. Replace or regenerate old reports deliberately when changing the model or the input for an existing shortcode. The dashboard treats ready reports as authoritative.

## Import and ask in ChatGPT after hosting

1. Connect a test account. Attach one or two Instagram Saved JSON files up to 25 MiB each and explicitly request import. This indexes available metadata and captions. An Instagram link alone contains no transcript.
2. Optionally run `.venv/bin/python -m src.evidence_transfer Clip7 Clip9 --output study.json` using actual local IDs with completed text. Review the private file in `data/processed/` before sharing. It contains those IDs, speech, timestamps and screen text. It omits cookies, media, private paths, Drive IDs and notes. Share only the selected evidence you intend to send to ChatGPT and the server.
3. Attach that single file and ask to import ReelMind evidence. Limit each export to 240 reels and 4 MiB. The server validates shape and timestamps, checks the entire batch against this account and skips existing knowledge. The attachment is user-supplied text. Validation cannot establish authenticity.
4. Ask “Compare the approaches in my AI agents reels. Link each source and distinguish captions from speech.” The client can call `get_reel_evidence` with a topic, collection or explicit IDs. It reviews at most 240 per search page. Check coverage and follow the cursor for additional pages. The default returns up to ten excerpts in a 6,000-byte compact JSON budget. MCP framing and client tokenization add overhead. Empty excerpts mean insufficient support. Use `save_insight` on request and `get_saved_insights` to revisit notes.

If ChatGPT displays `files: string[]`, deploy the current server and refresh the custom connection or rescan a submitted plugin. Start a fresh ChatGPT web conversation and attach the export again. The tool declares `openai/fileParams` and accepts file objects containing `file_id` and a temporary `download_url`. [OpenAI file inputs](https://developers.openai.com/plugins/reference#define-file-inputs) · [Refresh plugin metadata](https://developers.openai.com/plugins/deploy/connect-chatgpt#refresh-metadata)

ReelMind checks the download host on every redirect. If the deployment sets `REELMIND_FILE_HOSTS`, its comma-separated hosts replace the defaults. Leave the variable unset to use the built-in ChatGPT file hosts and storage families. Keep signed URLs private when investigating failures.

## Deployment handoff

The current target is one persistent Python server. The public service has no Instagram downloader, speech worker, dashboard, Gemini key or shared personal library. A Cloudflare endpoint alone does not run this container. Supabase integration and real OAuth interoperability remain untested.

```sh
docker build -f Dockerfile.mcp -t reelmind-mcp:local .
docker run --rm --env-file .env.mcp -e REELMIND_BIND_HOST=0.0.0.0 -e PORT=8000 \
  -e REELMIND_CATALOG_DIR=/library -v reelmind-library:/library \
  -p 127.0.0.1:8000:8000 reelmind-mcp:local
```

Create the ignored environment file locally. Use the HTTPS issuer, JWKS endpoint and stable resource URL ending in `/mcp` described in the [README](../README.md). Verify RS256, issuer, exact resource audience, expiry, subject and scope `reelmind:library`. A provider with a different audience, signing algorithm or registration model will need integration work. The sample package assumes OAuth dynamic client registration.

Route HTTPS to `/mcp` and `/.well-known/oauth-protected-resource/mcp`. Preserve the public Host header. Serve the website, support, terms and privacy pages separately. Verify access with two test accounts, token rejection, attachment delivery, persistent storage across restarts and deletion handling. The app limits authenticated tool calls to 90 per minute per subject including at most four imports. These counters are per process. Add edge limits, storage quotas, encrypted backups and retention controls before public use. Multiple hosts will need shared durable storage, tenant isolation, distributed limits and leased worker claims.

For SQLite to survive a Render redeploy, mount persistent storage at `REELMIND_CATALOG_DIR`. Render Free web services lose local SQLite files on restart, redeploy, or idle spin-down. [Render Free web services](https://render.com/docs/free#local-files-lost-on-redeploy)

## Submission checklist

Generate a new offline draft with `.venv/bin/python -m src.plugin_package --draft review.zip`. The ZIP contains only two public manifests. Production generation requires a new output filename and the flags `--site`, `--authorize`, `--token`, `--register` and `--publisher`. Use public endpoints only. Never package secrets or user data.

The manifest follows the [OpenAI submission example](https://developers.openai.com/plugins/deploy/submission). The [generic MCP schema](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json) disallows the server-level OAuth extension shown in that example. Keep the OAuth settings for the OpenAI draft and verify with the destination uploader. The local test checks structure and contents only.

Prepare a dedicated synthetic reviewer account seeded with the sample library. Run all five positive and three negative cases in the manifest. Record the walkthrough, supply its accessible URL, enter reviewer access separately and complete domain verification, branding and publisher details. Finalize the [policy drafts](PUBLIC_COPY.md) before review. No account was connected or submitted.

## Interview evidence

In one local run, lexical retrieval hit the expected result in the first five for 15 of 27 labeled questions. Hybrid retrieval hit 25 of 27. All three absent topics returned empty. The fixture is hand-authored and overlaps the concept vocabulary.

In the 63-record synthetic fixture, the full knowledge pages used 28,117 compact JSON bytes. The evidence pack used 1,677 bytes for ten passages, about 94% less. The fixture deliberately repeats seven lessons. Greedy maximal marginal relevance balances query overlap, search position and passage type against redundancy. Selection can omit useful context. It does not establish answer correctness.

A three-second synthetic silent clip took 635 ms on a first run and 46 ms when identical bytes were reused. This is a duplicate-cache experiment. It measures neither network downloads nor transcription throughput for 63 different videos.

**Resume example** — Built a restartable reel analysis queue with bounded concurrency and a 16-tool OAuth-protected MCP server. Reduced evidence payload size by 94% on a 63-record synthetic workload using deduplication and relevance-based selection.
