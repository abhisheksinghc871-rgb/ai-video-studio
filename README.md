# AI Video Studio (100% Free, Zero-Watermark)

A full-stack AI Video Studio with two core workflows powered by **only a single Gemini API key** and zero paid or rate-limited stock media API keys:

1. **YouTube Viral Clipper**: Downloads up to 1080p YouTube videos + English/Hindi captions via `yt-dlp`, uses **Gemini 2.5 Flash** to rank and timestamp the top viral moments, converts `16:9` to `9:16` (`1080x1920` sharp center video over a Gaussian-blurred background) or keeps `16:9`, and burns bold white captions with black outlines via FFmpeg.
2. **Prompt to Multi-Minute Video**: Generates a scene-by-scene script (`~135 words/min`, `0.5`–`10` mins) with Gemini 2.5 Flash, synthesizes natural Hindi/English voiceovers via `edge-tts`, renders **AI Generated Art + Ken Burns motion** (Pollinations.ai) or **HD Stock Videos** (`yt-dlp` `<60s` no-copyright search with automatic AI-image fallback), and burns synced subtitles into a single watermark-free MP4.

---

## Architecture

- **`backend/`** — Python FastAPI + FFmpeg + `yt-dlp` + `edge-tts` + `google-genai` (runs free on Google Colab, exposed via Cloudflare Quick Tunnel).
- **`frontend/`** — Next.js (App Router) + TypeScript + Tailwind CSS + Lucide Icons (deploys free on Vercel, stores settings in browser `localStorage`).
- **`colab_runner.ipynb`** — One-click Google Colab notebook to install dependencies, launch Uvicorn, and print your public `https://....trycloudflare.com` API URL.

---

## Step 1: Get a Free Gemini API Key

1. Open [Google AI Studio](https://aistudio.google.com/apikey).
2. Click **Create API key** and copy your key (`AIza...`).
3. Keep it handy—you will paste it directly into the web app's top bar (stored only in your browser's `localStorage`).

---

## Step 2: Run `backend/` on Google Colab

1. Push this repository to GitHub (recommended) **or** upload the `backend/` folder into `/content/ai-video-studio/` inside Google Colab.
2. Open [Google Colab](https://colab.research.google.com/) and upload **`colab_runner.ipynb`** from the root of this repo.
3. In **Cell 1 (`Locate or Clone Project Workspace`)**:
   - If you pushed to GitHub, paste your repository URL into `REPO_URL` (e.g., `https://github.com/your-username/ai-video-studio.git`).
   - If you uploaded `backend/` manually to `/content/ai-video-studio`, leave `REPO_URL` empty.
4. Click **Runtime → Run all**.
   - **Cell 2** installs `ffmpeg`, system fonts (`fonts-liberation`, `fonts-noto-core`), and `backend/requirements.txt`.
   - **Cell 3** starts `uvicorn backend.main:app --host 0.0.0.0 --port 8000` in the background and checks `GET /health`.
   - **Cell 4** downloads `cloudflared` and starts a tunnel to port `8000`.
5. Wait for **Cell 4** to print your public URL:
   ```text
   ====================================================================
   AI VIDEO STUDIO BACKEND IS LIVE!
   Public API URL : https://example-words-here.trycloudflare.com
   Health Check   : https://example-words-here.trycloudflare.com/health
   ====================================================================
   ```
6. Copy that `https://....trycloudflare.com` URL.

> **Note:** Colab Quick Tunnel URLs change each time you restart the Colab runtime. Simply paste the new URL into the frontend header whenever you start a fresh Colab session.

---

## Step 3: Deploy `frontend/` to Vercel

1. Push this repository to GitHub, GitLab, or Bitbucket.
2. Log in to [Vercel](https://vercel.com/) and click **Add New… → Project**.
3. Import your `ai-video-studio` repository.
4. **Important — Configure Root Directory**:
   - Under **Root Directory**, click **Edit** and select **`frontend`**.
   - Framework Preset will automatically detect **Next.js**.
   - No environment variables are required on Vercel.
5. Click **Deploy**.
6. Open your live Vercel URL (`https://your-app.vercel.app`):
   - Paste your Colab **Backend Server URL** (`https://....trycloudflare.com`) in the top bar.
   - Paste your **Gemini API Key** in the top bar.
   - Confirm the status badge turns green (**Engine Connected**).

---

## API Overview (`backend/main.py`)

| Endpoint | Method | Headers | Purpose |
| --- | --- | --- | --- |
| `/health` | `GET` | — | Checks `ffmpeg`/`ffprobe` availability and active jobs |
| `/api/voices` | `GET` | — | Lists recommended Edge-TTS Hindi & English voices |
| `/api/youtube/info` | `POST` | — | Fetches YouTube title, duration, thumbnail, and captions |
| `/api/youtube/clip` | `POST` | `X-Gemini-Key` | Queues a viral clip extraction & caption-burn job |
| `/api/video/generate` | `POST` | `X-Gemini-Key` | Queues a prompt-to-video generation job |
| `/api/jobs/{job_id}` | `GET` | — | Polls job progress (`0–100%`), stage message, and MP4 URLs |
| `/outputs/{job_id}/{file}` | `GET` | — | Serves rendered MP4 files (auto-cleaned after 2 hours) |

---

## Troubleshooting

- **YouTube says "Sign in to confirm you're not a bot"**: Expand **Advanced: Paste YouTube cookies.txt** in the YouTube Viral Clipper tab and paste Netscape-format cookies exported from a logged-in browser session.
- **Engine shows Disconnected**: Make sure Cell 3 and Cell 4 in Colab are still running and you pasted the `https://....trycloudflare.com` URL without a trailing slash or `/health`.
- **Disk usage on Colab**: Generated outputs in `backend/outputs/` and temporary files in `backend/temp/` are automatically deleted after **2 hours**.
