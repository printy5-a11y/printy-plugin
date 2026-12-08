# Publishing on GitHub & Hosting as a Public Remote MCP Server

This guide lets **anyone worldwide** (using Antigravity, Cursor, Claude Desktop, Claude Code, or ChatGPT Custom GPTs) use your AI Print-Ready Design Plugin without installing Python locally.

---

## Step 1: Push Repository to GitHub

```powershell
cd D:\Plugin
git init
git add .
git commit -m "Release AI Print-Ready Design Plugin + 7 Modular Skills + Remote MCP"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
git push -u origin main
```

Once pushed, developers and designers can install all 7 agent skills locally in seconds:
```bash
git clone https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
cd <YOUR_REPO>
python -m pip install -r requirements.txt
python install_skills.py --preset antigravity --global --force   # or --preset claude / --preset cursor
```

---

## Step 2: Deploy Publicly (1-Click Remote MCP + REST API + File Downloads)

`main.py` mounts the **Streamable HTTP MCP server** directly at `/mcp` alongside the FastAPI REST endpoints (`/docs`, `/openapi.json`, `/download/{filename}`) on a single HTTP port (`$PORT`).

### Option A: Render.com (`render.yaml` included)
1. Push your repo to GitHub.
2. Open [Render Dashboard](https://dashboard.render.com/) -> **New -> Blueprint** and select your GitHub repository.
3. Render automatically reads `render.yaml` and builds `Dockerfile`.
4. After the first deploy finishes, set `PUBLIC_BASE_URL` in Render **Environment** to your live service URL (e.g., `https://ai-print-design-plugin.onrender.com`) so returned `pdf_download_url`, `zip_download_url`, and `preview_url` links work anywhere.
5. *(Optional)* Set `GEMINI_API_KEY` if you want Imagen backgrounds & Gemini Vision QA; otherwise deterministic offline Pillow QA works out of the box.

### Option B: Any Docker Host (Railway / Fly.io / Cloud Run / VPS)
```bash
docker build -t ai-print-design-plugin .
docker run -p 8000:8000 \
  -e PUBLIC_BASE_URL=https://your-domain.com \
  -e OUTPUT_RETENTION_HOURS=24 \
  ai-print-design-plugin
```

Verify the live deployment:
- `GET https://your-domain.com/` -> returns service info + `remote_mcp_url`
- `GET https://your-domain.com/health` -> `{"status": "ok", ...}`
- `GET https://your-domain.com/docs` -> Interactive Swagger UI

---

## Step 3: How Other Users Connect to Your Remote MCP Server

Anyone can connect their AI client to your live Remote MCP URL (`https://your-domain.com/mcp`) with zero local Python setup:

### Antigravity / Cursor (`.cursor/mcp.json` or Antigravity MCP config)
```json
{
  "mcpServers": {
    "print-design-plugin": {
      "url": "https://your-domain.com/mcp"
    }
  }
}
```

### Claude Code CLI
```bash
claude mcp add --transport http print-design-plugin https://your-domain.com/mcp
```

### Local Skills + Remote MCP (Best Experience)
Users only need to download the lightweight `skills/` folder (so their agent follows all typography, bleed, and 8 business card archetype rules) while every PDF tool call executes on your hosted Remote MCP server!
