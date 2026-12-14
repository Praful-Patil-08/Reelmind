# Historical deployment ideas

Use the [tested local build and deployment checklist](BATCH_AND_PLUGIN.md). The options below are unverified. Pricing, signup and provider compatibility require confirmation. The default Dockerfile serves only the sample showcase. Each signed-in account starts with its own empty library.

## Earlier hosting ideas

ReelMind already includes an authenticated Streamable HTTP **Model Context Protocol (MCP)** server in `src/mcp_server.py`. Instead of paying for a server or GPT Builder tier, you can connect it directly to **ChatGPT Developer Mode** for `$0`.

---

## Option 1: Keep your personal library on your Mac ($0 via Cloudflare Tunnel)

Best when you want ChatGPT to search **your own saved reels** while keeping your SQLite database on your laptop.

1. **Create a free OAuth 2.0 app ($0):**
   - Sign up on a free tier provider such as **Auth0**, **Clerk**, or **Logto** (no credit card required).
   - Create an API/Audience matching your public MCP URL and note:
     - **Issuer URL** (`REELMIND_OAUTH_ISSUER`)
     - **JWKS URL** (`REELMIND_JWKS_URL`, usually `<issuer>/.well-known/jwks.json`)
2. **Start a free HTTPS tunnel to port 8000:**
   ```bash
   cloudflared tunnel --url http://127.0.0.1:8000
   ```
   Copy the generated `https://<random>.trycloudflare.com` URL.
3. **Start the ReelMind MCP server:**
   Use the variables in `.env.mcp.example`, setting `REELMIND_MCP_URL=https://<random>.trycloudflare.com/mcp`:
   ```bash
   .venv/bin/python -m src.mcp_server
   ```
4. **Connect in ChatGPT:**
   - Open ChatGPT **Settings → Security / Developer Settings** and enable **Developer mode**.
   - Open **Apps / Connectors → Add custom MCP server**.
   - Enter `https://<random>.trycloudflare.com/mcp` and your OAuth Client ID/Secret.
   - Authorize once. ChatGPT can now call `search_reels`, `recall_reel`, `get_reel_knowledge`, `list_collections`, and `create_collection`.

---

## Option 2: Always-on public demo for your resume ($0 via Render / Docker)

Best when you want a 24/7 link on your resume or portfolio using synthetic demo data (never upload personal exports to a public host):

1. Push the repository (without `data/raw/` or `.env`) to GitHub.
2. Create a **Free Web Service** on Render (or Hugging Face Spaces) using the included `Dockerfile` or `pip install -r requirements-mcp.txt`.
3. Set the start command to:
   ```bash
   python -m src.mcp_server
   ```
4. Set `REELMIND_BIND_HOST=0.0.0.0`, `REELMIND_OAUTH_ISSUER`, `REELMIND_JWKS_URL`, and `REELMIND_MCP_URL=https://<your-app>.onrender.com/mcp`.

---

## Resume bullet example

> **ReelMind MCP Plugin** — Built and deployed an OAuth 2.0-authenticated Streamable HTTP Model Context Protocol (MCP) server exposing hybrid FTS5 + semantic search and multimodal video/OCR knowledge extraction as live tools inside ChatGPT.
