"""Prompt-to-Video service: generates script via Gemini, voiceover via Edge-TTS, visuals via Pollinations or yt-dlp stock search, and renders subtitled MP4."""

from __future__ import annotations

import asyncio
import logging
import math
import re
import shutil
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

import edge_tts
import requests
import yt_dlp
from google.genai import types
from pydantic import BaseModel, Field

from .media_utils import (
    GEMINI_MODEL,
    OUTPUTS_DIR,
    TEMP_DIR,
    AspectRatio,
    SubtitleCue,
    build_subtitle_force_style,
    create_genai_client,
    expand_cue_into_chunks,
    get_media_duration,
    get_target_dimensions,
    parse_gemini_json,
    run_command,
    write_srt_file,
)

logger = logging.getLogger(__name__)

VisualMode = Literal["ai_images", "stock_video"]
WORDS_PER_MINUTE = 135

RECOMMENDED_VOICES: list[dict[str, str]] = [
    {"id": "hi-IN-MadhurNeural", "label": "Hindi (India) - Madhur (Male)", "language": "hi-IN"},
    {"id": "hi-IN-SwaraNeural", "label": "Hindi (India) - Swara (Female)", "language": "hi-IN"},
    {"id": "en-US-ChristopherNeural", "label": "English (US) - Christopher (Male)", "language": "en-US"},
    {"id": "en-US-JennyNeural", "label": "English (US) - Jenny (Female)", "language": "en-US"},
    {"id": "en-US-AriaNeural", "label": "English (US) - Aria (Female)", "language": "en-US"},
    {"id": "en-US-GuyNeural", "label": "English (US) - Guy (Male)", "language": "en-US"},
    {"id": "en-IN-PrabhatNeural", "label": "English (India) - Prabhat (Male)", "language": "en-IN"},
    {"id": "en-IN-NeerjaNeural", "label": "English (India) - Neerja (Female)", "language": "en-IN"},
]


class ScenePlan(BaseModel):
    """Single scene item returned by Gemini."""

    narration: str = Field(..., description="Spoken voiceover narration for this 7-12 second scene.")
    visual_query: str = Field(
        ...,
        description="Concise, descriptive English visual prompt or search query depicting this scene.",
    )


class VideoScriptPlan(BaseModel):
    """Complete scene-by-scene script returned by Gemini."""

    title: str = Field(..., description="Catchy video title.")
    scenes: list[ScenePlan] = Field(..., description="Ordered list of scenes (7-12 seconds each).")


def _slugify(text: str, max_len: int = 45) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()
    return (slug[:max_len] or "ai_video").strip("_")


def _voice_language_instruction(voice: str) -> str:
    lower = voice.lower()
    if lower.startswith("hi-"):
        return (
            "Write every `narration` in natural, conversational Hindi using Devanagari script "
            "(matching the Hindi voice). Keep `visual_query` in vivid, descriptive English."
        )
    if lower.startswith("en-in"):
        return (
            "Write every `narration` in clear, engaging Indian English. "
            "Keep `visual_query` in vivid, descriptive English."
        )
    lang_code = voice.split("-")[0] if "-" in voice else "en"
    if lang_code != "en":
        return (
            f"Write every `narration` in the natural language matching TTS voice `{voice}`. "
            "Keep `visual_query` in vivid, descriptive English."
        )
    return "Write both `narration` and `visual_query` in natural, engaging English."


def _generate_script_with_gemini(
    api_key: str,
    prompt: str,
    duration_minutes: float,
    aspect_ratio: AspectRatio,
    voice: str,
) -> VideoScriptPlan:
    """Calculate target word count (~135 wpm) and generate a 7-12s/scene JSON script."""
    client = create_genai_client(api_key)

    total_seconds = max(20.0, duration_minutes * 60.0)
    target_words = max(45, round(duration_minutes * WORDS_PER_MINUTE))
    target_scenes = max(3, round(total_seconds / 9.5))
    words_per_scene = max(14, round(target_words / target_scenes))
    language_rule = _voice_language_instruction(voice)

    system_prompt = (
        "You are an expert viral documentary & short-form video scriptwriter.\n"
        f"Create a compelling {duration_minutes:.1f}-minute ({int(total_seconds)} seconds) video script "
        f"for a {aspect_ratio} video based on the user's topic.\n\n"
        "Strict requirements:\n"
        f"- Total narration word count across all scenes MUST be close to {target_words} words (~135 words/minute).\n"
        f"- Generate approximately {target_scenes} scenes so each scene takes 7 to 12 seconds (~{words_per_scene} words per scene).\n"
        f"- {language_rule}\n"
        "- Open Scene 1 with a strong curiosity hook.\n"
        "- Each `visual_query` must describe a clear, concrete cinematic image/scene (no text overlays, no watermarks).\n"
        "- Return strict JSON matching the schema with `title` and `scenes` (`narration`, `visual_query`).\n\n"
        f"USER TOPIC / PROMPT:\n{prompt.strip()}"
    )

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=system_prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=VideoScriptPlan,
            temperature=0.7,
            max_output_tokens=8192,
        ),
    )

    data = parse_gemini_json(response.text)
    if isinstance(data, list):
        data = {"title": prompt[:50], "scenes": data}

    scenes_raw = data.get("scenes") or []
    cleaned_scenes: list[ScenePlan] = []
    for s in scenes_raw:
        narration = re.sub(r"\s+", " ", str(s.get("narration") or "")).strip()
        visual_query = re.sub(r"\s+", " ", str(s.get("visual_query") or "")).strip()
        if narration and visual_query:
            cleaned_scenes.append(ScenePlan(narration=narration, visual_query=visual_query))

    if not cleaned_scenes:
        raise RuntimeError("Gemini generated an empty script without valid scenes.")

    return VideoScriptPlan(
        title=str(data.get("title") or prompt[:50]).strip(),
        scenes=cleaned_scenes,
    )


async def _synthesize_voiceover_mp3(
    text: str,
    voice: str,
    output_mp3: Path,
    max_retries: int = 3,
) -> float:
    """Synthesize speech with edge-tts and measure exact duration via ffprobe."""
    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            communicate = edge_tts.Communicate(text=text, voice=voice)
            await communicate.save(str(output_mp3))
            if output_mp3.exists() and output_mp3.stat().st_size > 256:
                return await asyncio.to_thread(get_media_duration, output_mp3)
            raise RuntimeError("edge-tts produced an empty audio file.")
        except Exception as exc:
            last_err = exc
            logger.warning("edge-tts attempt %d/%d failed: %s", attempt, max_retries, exc)
            if attempt < max_retries:
                await asyncio.sleep(1.5 * attempt)

    raise RuntimeError(f"Failed to generate voiceover with edge-tts: {last_err}")


def _is_valid_image_bytes(data: bytes) -> bool:
    if len(data) < 2048:
        return False
    # PNG, JPEG, WEBP signatures
    return (
        data.startswith(b"\x89PNG\r\n\x1a\n")
        or data.startswith(b"\xff\xd8\xff")
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    )


def _create_fallback_backdrop(image_path: Path, width: int, height: int) -> None:
    """Create a clean dark gradient-like fallback frame with FFmpeg if image download fails."""
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=#111827:s={width}x{height}:d=1",
        "-frames:v",
        "1",
        str(image_path),
    ]
    run_command(cmd)


def _download_pollinations_image(
    visual_query: str,
    width: int,
    height: int,
    output_path: Path,
    scene_index: int,
    max_retries: int = 3,
) -> Path:
    """Download high-res AI image from Pollinations.ai with retries and fallback."""
    trimmed_query = re.sub(r"\s+", " ", visual_query).strip()[:220] or "cinematic landscape"
    base_query = f"{trimmed_query}, cinematic lighting, ultra detailed, photorealistic, no text, no watermark"
    for attempt in range(1, max_retries + 1):
        query_to_use = base_query if attempt < max_retries else trimmed_query
        encoded_query = urllib.parse.quote(query_to_use, safe="")
        seed = scene_index * 97 + attempt
        url = (
            f"https://image.pollinations.ai/prompt/{encoded_query}"
            f"?width={width}&height={height}&nologo=true&seed={seed}"
        )
        try:
            resp = requests.get(
                url,
                timeout=45,
                headers={"User-Agent": "AI-Video-Studio/1.0"},
            )
            if resp.status_code == 200 and _is_valid_image_bytes(resp.content):
                output_path.write_bytes(resp.content)
                return output_path
            logger.warning(
                "Pollinations returned status=%s bytes=%d on attempt %d",
                resp.status_code,
                len(resp.content),
                attempt,
            )
        except requests.RequestException as exc:
            logger.warning("Pollinations request error on attempt %d: %s", attempt, exc)

        if attempt < max_retries:
            time.sleep(2.0 * attempt)

    logger.warning("Pollinations failed for scene %d; generating fallback backdrop.", scene_index)
    _create_fallback_backdrop(output_path, width, height)
    return output_path


def _download_stock_video_clip(
    visual_query: str,
    work_dir: Path,
    scene_index: int,
) -> Path | None:
    """Search YouTube via yt-dlp for a <60s no-copyright stock clip without any external API key."""
    search_term = f"ytsearch1:{visual_query} no copyright stock footage"
    out_template = str(work_dir / f"stock_{scene_index:03d}.%(ext)s")

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "match_filter": yt_dlp.utils.match_filter_func("duration < 60 & !is_live"),
        "format": (
            "bestvideo[height<=1080][ext=mp4]/"
            "best[height<=1080][ext=mp4]/"
            "bestvideo[height<=1080]/best[height<=1080]"
        ),
        "outtmpl": out_template,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([search_term])
    except Exception as exc:
        logger.warning("yt-dlp stock search failed for scene %d (%r): %s", scene_index, visual_query, exc)
        return None

    candidates = [
        p
        for p in work_dir.glob(f"stock_{scene_index:03d}.*")
        if p.is_file() and p.stat().st_size > 10_000
    ]
    return candidates[0] if candidates else None


def _render_ken_burns_scene(
    image_path: Path,
    audio_path: Path,
    output_scene_mp4: Path,
    duration: float,
    width: int,
    height: int,
    scene_index: int,
) -> None:
    """Apply smooth FFmpeg zoompan Ken Burns effect on image matching exact audio duration."""
    fps = 30
    frames = max(1, math.ceil(duration * fps))
    pre_w = width * 2
    pre_h = height * 2

    motion_mode = scene_index % 4
    if motion_mode == 0:
        # Smooth zoom in toward center
        zoompan_expr = (
            f"zoompan=z='min(zoom+0.0010,1.18)':d={frames}:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
        )
    elif motion_mode == 1:
        # Smooth zoom out from center
        zoompan_expr = (
            f"zoompan=z='if(lte(zoom,1.0),1.18,max(1.001,zoom-0.0010))':d={frames}:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
        )
    elif motion_mode == 2:
        # Gentle pan left-to-right
        zoompan_expr = (
            f"zoompan=z='1.15':d={frames}:"
            f"x='(iw-iw/zoom)*min(1,on/{max(1, frames)})':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
        )
    else:
        # Gentle pan right-to-left
        zoompan_expr = (
            f"zoompan=z='1.15':d={frames}:"
            f"x='(iw-iw/zoom)*(1-min(1,on/{max(1, frames)}))':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
        )

    vf = (
        f"scale={pre_w}:{pre_h}:force_original_aspect_ratio=increase,"
        f"crop={pre_w}:{pre_h},setsar=1,{zoompan_expr},format=yuv420p"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(image_path),
        "-i",
        str(audio_path),
        "-vf",
        vf,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "17",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-b:a",
        "192k",
        str(output_scene_mp4),
    ]
    run_command(cmd)


def _render_stock_clip_scene(
    stock_video: Path,
    audio_path: Path,
    output_scene_mp4: Path,
    duration: float,
    width: int,
    height: int,
) -> None:
    """Crop/scale stock footage to target aspect ratio and loop/trim to exact audio duration."""
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},fps=30,setsar=1,format=yuv420p"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-stream_loop",
        "-1",
        "-i",
        str(stock_video),
        "-i",
        str(audio_path),
        "-vf",
        vf,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "17",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-b:a",
        "192k",
        str(output_scene_mp4),
    ]
    run_command(cmd)


def _render_ai_image_scene_with_fallback(
    visual_query: str,
    audio_path: Path,
    scene_mp4: Path,
    duration: float,
    width: int,
    height: int,
    scene_index: int,
    img_path: Path,
) -> None:
    """Download AI image and render Ken Burns scene, falling back to solid backdrop if image is corrupt."""
    _download_pollinations_image(visual_query, width, height, img_path, scene_index)
    try:
        _render_ken_burns_scene(
            img_path,
            audio_path,
            scene_mp4,
            duration,
            width,
            height,
            scene_index,
        )
    except Exception as exc:
        logger.warning(
            "Ken Burns render failed for downloaded image on scene %d (%s); using fallback backdrop.",
            scene_index,
            exc,
        )
        _create_fallback_backdrop(img_path, width, height)
        _render_ken_burns_scene(
            img_path,
            audio_path,
            scene_mp4,
            duration,
            width,
            height,
            scene_index,
        )


def _merge_scenes_and_burn_subtitles(
    scene_files: list[Path],
    work_dir: Path,
    srt_filename: str | None,
    output_path: Path,
    aspect_ratio: AspectRatio,
) -> None:
    """Concatenate all scene MP4s and burn bold stylized subtitles into final watermark-free MP4."""
    concat_file = work_dir / "concat_list.txt"
    concat_lines = [f"file '{scene.name}'" for scene in scene_files]
    concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    if srt_filename:
        force_style = build_subtitle_force_style(aspect_ratio)
        vf = f"subtitles={srt_filename}:force_style='{force_style}',format=yuv420p"
    else:
        vf = "format=yuv420p"

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        concat_file.name,
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_path.resolve()),
    ]
    run_command(cmd, cwd=work_dir)


async def generate_prompt_video(
    prompt: str,
    api_key: str,
    duration_minutes: float = 1.0,
    aspect_ratio: AspectRatio = "9:16",
    voice: str = "en-US-ChristopherNeural",
    visual_mode: VisualMode = "ai_images",
    job_id: str | None = None,
    progress_callback: Callable[[int, str], None | Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """End-to-end prompt-to-video pipeline producing a single watermark-free subtitled MP4."""
    async def report(pct: int, msg: str) -> None:
        if progress_callback:
            res = progress_callback(pct, msg)
            if asyncio.iscoroutine(res):
                await res

    if not (0.5 <= duration_minutes <= 10.0):
        raise ValueError("duration_minutes must be between 0.5 and 10.0.")

    resolved_job_id = job_id or f"video_{uuid.uuid4().hex[:12]}"
    work_dir = TEMP_DIR / resolved_job_id
    out_dir = OUTPUTS_DIR / resolved_job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    width, height = get_target_dimensions(aspect_ratio)
    max_words = 4 if aspect_ratio == "9:16" else 7
    max_chars = 26 if aspect_ratio == "9:16" else 44

    try:
        await report(5, f"Generating scene-by-scene script with {GEMINI_MODEL}...")
        script = await asyncio.to_thread(
            _generate_script_with_gemini,
            api_key,
            prompt,
            duration_minutes,
            aspect_ratio,
            voice,
        )

        total_scenes = len(script.scenes)
        scene_files: list[Path] = []
        master_cues: list[SubtitleCue] = []
        timeline_offset = 0.0
        scene_summaries: list[dict[str, Any]] = []

        for idx, scene in enumerate(script.scenes, start=1):
            base_pct = 12 + int(((idx - 1) / max(1, total_scenes)) * 75)
            await report(base_pct, f"Scene {idx}/{total_scenes}: generating voiceover & visuals...")

            audio_path = work_dir / f"voice_{idx:03d}.mp3"
            audio_duration = await _synthesize_voiceover_mp3(
                text=scene.narration,
                voice=voice,
                output_mp3=audio_path,
            )

            scene_mp4 = work_dir / f"scene_{idx:03d}.mp4"
            used_mode = visual_mode

            if visual_mode == "stock_video":
                stock_path = await asyncio.to_thread(
                    _download_stock_video_clip,
                    scene.visual_query,
                    work_dir,
                    idx,
                )
                if stock_path is not None:
                    try:
                        await asyncio.to_thread(
                            _render_stock_clip_scene,
                            stock_path,
                            audio_path,
                            scene_mp4,
                            audio_duration,
                            width,
                            height,
                        )
                    except Exception as exc:
                        logger.warning(
                            "Stock clip render failed on scene %d (%s); falling back to ai_images.",
                            idx,
                            exc,
                        )
                        stock_path = None

                if stock_path is None:
                    used_mode = "ai_images_fallback"
                    img_path = work_dir / f"img_{idx:03d}.png"
                    await asyncio.to_thread(
                        _render_ai_image_scene_with_fallback,
                        scene.visual_query,
                        audio_path,
                        scene_mp4,
                        audio_duration,
                        width,
                        height,
                        idx,
                        img_path,
                    )
            else:
                img_path = work_dir / f"img_{idx:03d}.png"
                await asyncio.to_thread(
                    _render_ai_image_scene_with_fallback,
                    scene.visual_query,
                    audio_path,
                    scene_mp4,
                    audio_duration,
                    width,
                    height,
                    idx,
                    img_path,
                )

            scene_files.append(scene_mp4)

            # Record exact subtitle cues synchronized to ffprobe audio duration
            scene_cues = expand_cue_into_chunks(
                start=timeline_offset,
                end=timeline_offset + audio_duration,
                text=scene.narration,
                max_words=max_words,
                max_chars=max_chars,
            )
            master_cues.extend(scene_cues)

            scene_summaries.append(
                {
                    "scene": idx,
                    "start_time": round(timeline_offset, 2),
                    "duration": round(audio_duration, 2),
                    "narration": scene.narration,
                    "visual_query": scene.visual_query,
                    "visual_mode_used": used_mode,
                }
            )
            timeline_offset += audio_duration

        await report(90, "Merging scenes and burning stylized subtitles...")
        srt_filename: str | None = None
        if master_cues:
            srt_filename = "master.srt"
            write_srt_file(master_cues, work_dir / srt_filename)

        filename = f"{_slugify(script.title)}.mp4"
        output_path = out_dir / filename

        await asyncio.to_thread(
            _merge_scenes_and_burn_subtitles,
            scene_files,
            work_dir,
            srt_filename,
            output_path,
            aspect_ratio,
        )

        final_duration = await asyncio.to_thread(get_media_duration, output_path)
        await report(100, "Video generation complete.")

        return {
            "job_id": resolved_job_id,
            "title": script.title,
            "aspect_ratio": aspect_ratio,
            "voice": voice,
            "visual_mode": visual_mode,
            "duration": round(final_duration, 2),
            "scene_count": total_scenes,
            "filename": filename,
            "url": f"/outputs/{resolved_job_id}/{filename}",
            "scenes": scene_summaries,
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
