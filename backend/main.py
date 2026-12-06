"""FastAPI backend for AI Video Studio (YouTube Clipper + Prompt-to-Video)."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

try:
    from .services.media_utils import OUTPUTS_DIR, TEMP_DIR, AspectRatio, check_media_binaries
    from .services.prompt_video import RECOMMENDED_VOICES, generate_prompt_video
    from .services.real_video_gen import generate_real_ai_video
    from .services.youtube_clipper import fetch_youtube_info, generate_viral_clips
except ImportError:
    from services.media_utils import OUTPUTS_DIR, TEMP_DIR, AspectRatio, check_media_binaries
    from services.prompt_video import RECOMMENDED_VOICES, generate_prompt_video
    from services.real_video_gen import generate_real_ai_video
    from services.youtube_clipper import fetch_youtube_info, generate_viral_clips

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ai_video_studio")

CLEANUP_MAX_AGE_SECONDS = 2 * 60 * 60  # 2 hours
CLEANUP_INTERVAL_SECONDS = 10 * 60  # Run every 10 minutes

JOBS: dict[str, dict[str, Any]] = {}


def require_gemini_key(
    x_gemini_key: str | None = Header(default=None, alias="X-Gemini-Key"),
) -> str:
    """Extract and validate the X-Gemini-Key request header."""
    if not x_gemini_key or not x_gemini_key.strip():
        raise HTTPException(
            status_code=401,
            detail="Missing X-Gemini-Key header. Provide your Gemini API key in X-Gemini-Key.",
        )
    return x_gemini_key.strip()


def cleanup_expired_files(max_age_seconds: int = CLEANUP_MAX_AGE_SECONDS) -> int:
    """Delete generated outputs and temp directories older than max_age_seconds."""
    now = time.time()
    removed = 0

    for base_dir in (OUTPUTS_DIR, TEMP_DIR):
        if not base_dir.exists():
            continue
        for entry in base_dir.iterdir():
            try:
                newest_mtime = entry.stat().st_mtime
                if entry.is_dir():
                    for child in entry.rglob("*"):
                        try:
                            newest_mtime = max(newest_mtime, child.stat().st_mtime)
                        except OSError:
                            continue
                if (now - newest_mtime) > max_age_seconds:
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
                    removed += 1
            except OSError as exc:
                logger.warning("Failed during cleanup of %s: %s", entry, exc)

    # Prune old finished job records from memory
    stale_ids = [
        jid
        for jid, job in JOBS.items()
        if job.get("status") in {"completed", "failed"}
        and (now - float(job.get("updated_at", now))) > max_age_seconds
    ]
    for jid in stale_ids:
        JOBS.pop(jid, None)

    if removed:
        logger.info("Cleaned up %d expired file/folder entries older than %ds.", removed, max_age_seconds)
    return removed


async def _periodic_cleanup_loop() -> None:
    while True:
        try:
            await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
            await asyncio.to_thread(cleanup_expired_files)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.exception("Error in periodic cleanup loop: %s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI):
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    cleanup_expired_files()
    cleanup_task = asyncio.create_task(_periodic_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="AI Video Studio API",
    description="100% free, zero-watermark AI Video Studio powered by Gemini 3.5 Flash Lite, yt-dlp, Edge-TTS, Pollinations, and FFmpeg.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Length", "Accept-Ranges", "Content-Range"],
)

OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/outputs", StaticFiles(directory=str(OUTPUTS_DIR)), name="outputs")


# --- Request / Response Models ---


class YouTubeInfoRequest(BaseModel):
    url: str = Field(..., min_length=5, description="YouTube video URL.")
    cookies_txt: str | None = Field(default=None, description="Optional Netscape cookies.txt content.")


class YouTubeClipRequest(BaseModel):
    url: str = Field(..., min_length=5, description="YouTube video URL.")
    num_clips: int = Field(default=3, ge=1, le=10, description="Number of viral clips to extract.")
    clip_duration: int = Field(default=45, ge=10, le=180, description="Target duration per clip in seconds.")
    aspect_ratio: AspectRatio = Field(default="9:16", description="Output aspect ratio: 9:16 or 16:9.")
    cookies_txt: str | None = Field(default=None, description="Optional Netscape cookies.txt content.")


class PromptVideoRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=4000, description="Topic or creative prompt for the video.")
    duration_seconds: int = Field(default=20, ge=5, le=600, description="Target video length in seconds (10, 20, 30, 45, 60).")
    duration_minutes: float | None = Field(default=None, ge=0.5, le=10.0, description="Optional legacy duration in minutes.")
    aspect_ratio: AspectRatio = Field(default="9:16", description="Output aspect ratio: 9:16 or 16:9.")
    voice: str = Field(default="en-US-ChristopherNeural", min_length=3, description="Edge-TTS voice ID.")
    visual_mode: Literal["real_ai_video", "ai_images", "stock_video"] = Field(
        default="real_ai_video",
        description="Visual mode: real_ai_video (T4 GPU), ai_images, or stock_video.",
    )
    include_voiceover: bool = Field(default=False, description="Whether to generate Edge-TTS voiceover & burned subtitles.")


class JobResponse(BaseModel):
    job_id: str
    job_type: Literal["youtube_clip", "prompt_video"]
    status: Literal["queued", "processing", "completed", "failed"]
    progress: int
    message: str
    created_at: float
    updated_at: float
    result: dict[str, Any] | None = None
    error: str | None = None


def _update_job(job_id: str, **updates: Any) -> None:
    if job_id in JOBS:
        JOBS[job_id].update(updates)
        JOBS[job_id]["updated_at"] = time.time()


def _create_job(job_id: str, job_type: Literal["youtube_clip", "prompt_video"], message: str) -> dict[str, Any]:
    now = time.time()
    job = {
        "job_id": job_id,
        "job_type": job_type,
        "status": "queued",
        "progress": 0,
        "message": message,
        "created_at": now,
        "updated_at": now,
        "result": None,
        "error": None,
    }
    JOBS[job_id] = job
    return job


async def _run_youtube_clip_job(job_id: str, req: YouTubeClipRequest, api_key: str) -> None:
    _update_job(job_id, status="processing", progress=2, message="Starting YouTube clipper pipeline...")

    def on_progress(pct: int, msg: str) -> None:
        _update_job(job_id, status="processing", progress=pct, message=msg)

    try:
        result = await asyncio.to_thread(
            generate_viral_clips,
            url=req.url,
            api_key=api_key,
            num_clips=req.num_clips,
            clip_duration=req.clip_duration,
            aspect_ratio=req.aspect_ratio,
            cookies_txt=req.cookies_txt,
            job_id=job_id,
            progress_callback=on_progress,
        )
        _update_job(
            job_id,
            status="completed",
            progress=100,
            message=f"Generated {len(result.get('clips', []))} clip(s).",
            result=result,
        )
    except Exception as exc:
        logger.exception("YouTube clip job %s failed: %s", job_id, exc)
        _update_job(
            job_id,
            status="failed",
            message="YouTube clip generation failed.",
            error=str(exc),
        )


async def _run_prompt_video_job(job_id: str, req: PromptVideoRequest, api_key: str) -> None:
    _update_job(job_id, status="processing", progress=2, message="Starting prompt-to-video pipeline...")

    def on_progress(pct: int, msg: str) -> None:
        _update_job(job_id, status="processing", progress=pct, message=msg)

    try:
        if req.visual_mode == "real_ai_video":
            duration_sec = req.duration_seconds
            if req.duration_minutes is not None and req.duration_seconds == 20:
                duration_sec = int(round(req.duration_minutes * 60))
            result = await generate_real_ai_video(
                prompt=req.prompt,
                api_key=api_key,
                duration_seconds=duration_sec,
                aspect_ratio=req.aspect_ratio,
                include_voiceover=req.include_voiceover,
                voice=req.voice,
                job_id=job_id,
                progress_callback=on_progress,
            )
        else:
            duration_mins = (
                req.duration_minutes
                if req.duration_minutes is not None
                else max(0.5, min(10.0, req.duration_seconds / 60.0))
            )
            result = await generate_prompt_video(
                prompt=req.prompt,
                api_key=api_key,
                duration_minutes=duration_mins,
                aspect_ratio=req.aspect_ratio,
                voice=req.voice,
                visual_mode=req.visual_mode,
                job_id=job_id,
                progress_callback=on_progress,
            )
        _update_job(
            job_id,
            status="completed",
            progress=100,
            message="Video generation complete.",
            result=result,
        )
    except Exception as exc:
        logger.exception("Prompt video job %s failed: %s", job_id, exc)
        _update_job(
            job_id,
            status="failed",
            message="Prompt video generation failed.",
            error=str(exc),
        )


# --- Routes ---


@app.get("/health")
async def health_check() -> dict[str, Any]:
    """Health check reporting binary availability and active job stats."""
    binaries = check_media_binaries()
    active_jobs = sum(1 for j in JOBS.values() if j["status"] in {"queued", "processing"})
    return {
        "status": "ok" if all(binaries.values()) else "degraded",
        "binaries": binaries,
        "outputs_dir": str(OUTPUTS_DIR),
        "active_jobs": active_jobs,
        "cleanup_max_age_seconds": CLEANUP_MAX_AGE_SECONDS,
    }


@app.get("/api/voices")
async def list_voices() -> dict[str, Any]:
    """Return recommended Edge-TTS voice presets."""
    return {"voices": RECOMMENDED_VOICES}


@app.post("/api/youtube/info")
async def youtube_info(req: YouTubeInfoRequest) -> dict[str, Any]:
    """Fetch YouTube video title, duration, thumbnail, and available caption tracks."""
    try:
        return await asyncio.to_thread(fetch_youtube_info, req.url, req.cookies_txt)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/youtube/clip", response_model=JobResponse)
async def create_youtube_clips(
    req: YouTubeClipRequest,
    api_key: str = Depends(require_gemini_key),
    sync: bool = Query(default=False, description="Wait for completion instead of returning immediately."),
) -> dict[str, Any]:
    """Start a YouTube viral clip extraction job."""
    job_id = f"clip_{uuid.uuid4().hex[:12]}"
    job = _create_job(job_id, "youtube_clip", "Queued YouTube clip extraction...")

    if sync:
        await _run_youtube_clip_job(job_id, req, api_key)
        if JOBS[job_id]["status"] == "failed":
            raise HTTPException(status_code=500, detail=JOBS[job_id]["error"])
        return JOBS[job_id]

    asyncio.create_task(_run_youtube_clip_job(job_id, req, api_key))
    return job


@app.post("/api/video/generate", response_model=JobResponse)
async def create_prompt_video(
    req: PromptVideoRequest,
    api_key: str = Depends(require_gemini_key),
    sync: bool = Query(default=False, description="Wait for completion instead of returning immediately."),
) -> dict[str, Any]:
    """Start a prompt-to-video generation job."""
    job_id = f"video_{uuid.uuid4().hex[:12]}"
    job = _create_job(job_id, "prompt_video", "Queued prompt-to-video generation...")

    if sync:
        await _run_prompt_video_job(job_id, req, api_key)
        if JOBS[job_id]["status"] == "failed":
            raise HTTPException(status_code=500, detail=JOBS[job_id]["error"])
        return JOBS[job_id]

    asyncio.create_task(_run_prompt_video_job(job_id, req, api_key))
    return job


@app.get("/api/jobs/{job_id}", response_model=JobResponse)
async def get_job_status(job_id: str) -> dict[str, Any]:
    """Poll job progress, status, and resulting output URLs."""
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id!r} not found.")
    return job


@app.get("/api/download/{file_path:path}")
async def download_output_file(file_path: str) -> FileResponse:
    """Directly download a generated MP4 with Content-Disposition attachment header."""
    cleaned = file_path.strip().lstrip("/")
    if cleaned.startswith("outputs/"):
        cleaned = cleaned[len("outputs/") :]

    outputs_root = OUTPUTS_DIR.resolve()
    target_path = (outputs_root / cleaned).resolve()

    if not target_path.is_relative_to(outputs_root):
        raise HTTPException(status_code=403, detail="Access denied.")
    if not target_path.is_file():
        raise HTTPException(status_code=404, detail="Requested video file not found.")

    return FileResponse(
        path=str(target_path),
        media_type="video/mp4",
        filename=target_path.name,
        headers={"Content-Disposition": f'attachment; filename="{target_path.name}"'},
    )
