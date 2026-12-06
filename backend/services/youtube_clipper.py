"""YouTube Clipper service: downloads YouTube videos, finds viral clips via Gemini, and renders 9:16 or 16:9 subtitled MP4s."""

from __future__ import annotations

import html
import logging
import re
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

import yt_dlp
from faster_whisper import WhisperModel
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
    parse_gemini_json,
    run_command,
    write_srt_file,
)

logger = logging.getLogger(__name__)

PREFERRED_SUB_LANGS = ["en", "en-US", "en-GB", "en-IN", "en-orig", "hi", "hi-IN", "hi-Latn"]
YOUTUBE_EXTRACTOR_ARGS: dict[str, dict[str, list[str]]] = {
    "youtube": {"player_client": ["android", "web"]}
}

_WHISPER_LOCK = threading.Lock()
_WHISPER_MODEL: WhisperModel | None = None


def _get_whisper_model() -> WhisperModel:
    """Lazy-load and cache faster-whisper base model with int8 quantization."""
    global _WHISPER_MODEL
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is None:
            try:
                _WHISPER_MODEL = WhisperModel("base", device="auto", compute_type="int8")
            except Exception as exc:
                logger.warning("WhisperModel(device='auto') failed (%s); falling back to CPU int8.", exc)
                _WHISPER_MODEL = WhisperModel("base", device="cpu", compute_type="int8")
        return _WHISPER_MODEL


class ViralClipIdea(BaseModel):
    """Schema for a single viral clip selected by Gemini."""

    start_time: float = Field(..., description="Clip start time in seconds.")
    end_time: float = Field(..., description="Clip end time in seconds.")
    viral_score: int = Field(..., ge=1, le=100, description="Estimated viral potential from 1 to 100.")
    title: str = Field(..., description="Catchy short title for the clip.")
    reason: str = Field(..., description="Why this moment is engaging or likely to go viral.")


class ViralClipsResponse(BaseModel):
    """Strict JSON wrapper returned by Gemini."""

    clips: list[ViralClipIdea]


def _slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()
    return (slug[:max_len] or "clip").strip("_")


def _write_cookies_file(cookies_txt: str | None, work_dir: Path) -> Path | None:
    if not cookies_txt or not cookies_txt.strip():
        return None
    cookies_path = work_dir / "cookies.txt"
    cookies_path.write_text(cookies_txt.strip() + "\n", encoding="utf-8")
    return cookies_path


def _parse_timestamp_to_seconds(value: Any) -> float:
    """Parse numeric seconds or HH:MM:SS(.mmm) / MM:SS(.mmm) timestamp string to seconds."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", ".")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    parts = text.split(":")
    if len(parts) == 2:
        mins, secs = parts
        return int(mins) * 60 + float(secs)
    if len(parts) == 3:
        hours, mins, secs = parts
        return int(hours) * 3600 + int(mins) * 60 + float(secs)
    raise ValueError(f"Unrecognized timestamp format: {value!r}")


def _clean_caption_text(raw_lines: list[str]) -> str:
    cleaned_lines: list[str] = []
    for line in raw_lines:
        # Remove VTT/ASS inline tags like <00:00:01.000>, <c>, <b>, {\an8}
        no_tags = re.sub(r"<[^>]+>", "", line)
        no_tags = re.sub(r"\{\\[^}]+\}", "", no_tags)
        decoded = html.unescape(no_tags)
        normalized = re.sub(r"\s+", " ", decoded).strip()
        if normalized:
            cleaned_lines.append(normalized)
    return " ".join(cleaned_lines).strip()


def parse_subtitle_file(sub_path: Path) -> list[SubtitleCue]:
    """Parse an SRT or VTT subtitle file into clean, deduplicated SubtitleCue entries."""
    content = sub_path.read_text(encoding="utf-8", errors="replace")
    content = content.replace("\r\n", "\n").replace("\r", "\n")

    timestamp_re = re.compile(
        r"(?P<start>(?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*(?P<end>(?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})"
    )

    raw_cues: list[SubtitleCue] = []
    blocks = re.split(r"\n{2,}", content)

    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        first_upper = lines[0].upper()
        if first_upper.startswith("WEBVTT") or first_upper.startswith("NOTE") or first_upper.startswith("STYLE"):
            continue

        ts_idx = -1
        ts_match: re.Match[str] | None = None
        for idx, line in enumerate(lines):
            m = timestamp_re.search(line)
            if m:
                ts_idx = idx
                ts_match = m
                break

        if ts_match is None:
            continue

        start = _parse_timestamp_to_seconds(ts_match.group("start"))
        end = _parse_timestamp_to_seconds(ts_match.group("end"))
        if end <= start:
            continue

        text_lines = lines[ts_idx + 1 :]
        if not text_lines:
            continue

        # Handle YouTube auto-caption rolling 2-line duplicates
        cleaned_line_list: list[str] = []
        for ln in text_lines:
            cleaned = _clean_caption_text([ln])
            if cleaned:
                cleaned_line_list.append(cleaned)

        if not cleaned_line_list:
            continue

        raw_cues.append(SubtitleCue(start=start, end=end, text="\n".join(cleaned_line_list)))

    # Deduplicate rolling YouTube auto-caption cues where line 1 repeats previous line
    deduped: list[SubtitleCue] = []
    last_emitted_line = ""
    for cue in raw_cues:
        lines = cue.text.split("\n")
        if len(lines) > 1 and lines[0] == last_emitted_line:
            lines = lines[1:]
        joined = " ".join(lines).strip()
        if not joined or joined == last_emitted_line:
            continue
        last_emitted_line = lines[-1]
        deduped.append(SubtitleCue(start=cue.start, end=cue.end, text=joined))

    return deduped


def _pick_best_subtitle_file(sub_dir: Path) -> Path | None:
    """Select the best downloaded subtitle file prioritizing English then Hindi."""
    candidates = [
        p
        for p in sub_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".srt", ".vtt"}
    ]
    if not candidates:
        return None

    def score_file(path: Path) -> tuple[int, int]:
        name_lower = path.name.lower()
        lang_rank = len(PREFERRED_SUB_LANGS) + 10
        for idx, lang in enumerate(PREFERRED_SUB_LANGS):
            if f".{lang.lower()}." in name_lower:
                lang_rank = idx
                break
        if lang_rank > len(PREFERRED_SUB_LANGS):
            if ".en" in name_lower:
                lang_rank = len(PREFERRED_SUB_LANGS)
            elif ".hi" in name_lower:
                lang_rank = len(PREFERRED_SUB_LANGS) + 1
        ext_rank = 0 if path.suffix.lower() == ".srt" else 1
        return (lang_rank, ext_rank)

    candidates.sort(key=score_file)
    return candidates[0]


def _select_native_subtitle_langs(info: dict[str, Any]) -> list[str]:
    """Select native (non-auto-translated) subtitle language codes to avoid YouTube HTTP 429."""
    manual_subs = info.get("subtitles") or {}
    auto_subs = info.get("automatic_captions") or {}
    video_lang = str(info.get("language") or "").strip().lower()

    selected: list[str] = []

    # 1. Prefer creator-uploaded native manual subtitles (English or Hindi)
    for lang in PREFERRED_SUB_LANGS:
        if lang in manual_subs and lang not in selected:
            selected.append(lang)
    for lang in manual_subs:
        low = lang.lower()
        if (low.startswith("en") or low.startswith("hi")) and lang not in selected:
            selected.append(lang)

    # 2. Only include native auto-captions (skip auto-translated tracks containing tlang= in URL)
    for lang, formats in auto_subs.items():
        if not isinstance(formats, list):
            continue
        is_translated = any("tlang=" in str(fmt.get("url") or "") for fmt in formats if isinstance(fmt, dict))
        if is_translated:
            continue
        low = lang.lower()
        if (
            low.endswith("-orig")
            or (video_lang and low.startswith(video_lang))
            or low in {"en", "en-us", "en-gb", "hi", "hi-in"}
        ):
            if lang not in selected:
                selected.append(lang)

    return selected


def _transcribe_with_faster_whisper(
    source_video: Path,
    work_dir: Path,
) -> list[SubtitleCue]:
    """Extract audio and transcribe locally with faster-whisper as fallback when captions fail."""
    audio_wav = work_dir / "whisper_audio.wav"
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(source_video.resolve()),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        str(audio_wav.resolve()),
    ]
    try:
        run_command(cmd)
    except Exception as exc:
        raise RuntimeError(
            "Subtitles failed to download (e.g. HTTP 429) and audio extraction for Whisper fallback failed. "
            f"Details: {exc}"
        ) from exc

    if not audio_wav.exists() or audio_wav.stat().st_size < 1024:
        raise RuntimeError("No audio stream found in downloaded video for Whisper transcription.")

    model = _get_whisper_model()
    segments, _info = model.transcribe(str(audio_wav), beam_size=5)

    cues: list[SubtitleCue] = []
    for seg in segments:
        text = re.sub(r"\s+", " ", (seg.text or "")).strip()
        start = float(seg.start)
        end = float(seg.end)
        if text and end > start:
            cues.append(SubtitleCue(start=start, end=end, text=text))

    if not cues:
        raise RuntimeError("faster-whisper completed but produced no speech segments.")

    return cues


def fetch_youtube_info(url: str, cookies_txt: str | None = None) -> dict[str, Any]:
    """Fetch YouTube video metadata and available English/Hindi subtitle languages without downloading."""
    work_dir = TEMP_DIR / f"info_{uuid.uuid4().hex[:10]}"
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        cookies_path = _write_cookies_file(cookies_txt, work_dir)
        ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "extractor_args": YOUTUBE_EXTRACTOR_ARGS,
        }
        if cookies_path:
            ydl_opts["cookiefile"] = str(cookies_path)

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        if not info:
            raise RuntimeError("yt-dlp returned empty metadata for URL.")

        manual_subs = list((info.get("subtitles") or {}).keys())
        auto_subs = list((info.get("automatic_captions") or {}).keys())

        return {
            "id": info.get("id"),
            "title": info.get("title") or "Untitled Video",
            "duration": float(info.get("duration") or 0),
            "channel": info.get("uploader") or info.get("channel") or "Unknown",
            "thumbnail": info.get("thumbnail"),
            "webpage_url": info.get("webpage_url") or url,
            "available_subtitles": sorted(set(manual_subs + auto_subs)),
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _download_video_and_subtitles(
    url: str,
    work_dir: Path,
    cookies_path: Path | None,
    report: Callable[[int, str], None] | None = None,
) -> tuple[Path, list[SubtitleCue], dict[str, Any]]:
    """Download up to 1080p MP4 and extract native subtitles, falling back to faster-whisper on 429/missing."""
    sub_dir = work_dir / "subs"
    sub_dir.mkdir(parents=True, exist_ok=True)

    # 1. Fetch metadata first (no subtitle downloads yet)
    meta_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "extractor_args": YOUTUBE_EXTRACTOR_ARGS,
    }
    if cookies_path:
        meta_opts["cookiefile"] = str(cookies_path)

    with yt_dlp.YoutubeDL(meta_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        raise RuntimeError("Failed to fetch YouTube video information.")

    # 2. Download video up to 1080p MP4 (never aborted by subtitle 429s)
    if report:
        report(12, "Downloading YouTube video (up to 1080p MP4)...")
    video_template = str(work_dir / "source.%(ext)s")
    dl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "extractor_args": YOUTUBE_EXTRACTOR_ARGS,
        "format": (
            "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/"
            "bestvideo[height<=1080]+bestaudio/"
            "best[height<=1080][ext=mp4]/best[height<=1080]"
        ),
        "merge_output_format": "mp4",
        "outtmpl": video_template,
    }
    if cookies_path:
        dl_opts["cookiefile"] = str(cookies_path)

    with yt_dlp.YoutubeDL(dl_opts) as ydl:
        ydl.download([url])

    mp4_candidates = sorted(work_dir.glob("source*.mp4"))
    if not mp4_candidates:
        other_candidates = [p for p in work_dir.glob("source.*") if p.is_file()]
        if not other_candidates:
            raise RuntimeError("yt-dlp finished without producing a video file.")
        source_video = other_candidates[0]
    else:
        source_video = mp4_candidates[0]

    # 3. Best-effort native subtitle download (ignoreerrors=True so HTTP 429 never crashes)
    cues: list[SubtitleCue] = []
    native_langs = _select_native_subtitle_langs(info)
    if native_langs:
        if report:
            report(22, "Fetching native YouTube subtitles...")
        sub_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "ignoreerrors": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": native_langs,
            "subtitlesformat": "srt/vtt/best",
            "extractor_args": YOUTUBE_EXTRACTOR_ARGS,
            "outtmpl": str(sub_dir / "video.%(ext)s"),
        }
        if cookies_path:
            sub_opts["cookiefile"] = str(cookies_path)

        try:
            with yt_dlp.YoutubeDL(sub_opts) as ydl:
                ydl.download([url])
        except Exception as exc:
            logger.warning("Subtitle download failed (%s); will fall back to faster-whisper.", exc)

        sub_file = _pick_best_subtitle_file(sub_dir)
        if sub_file:
            try:
                cues = parse_subtitle_file(sub_file)
            except Exception as exc:
                logger.warning("Failed to parse subtitle file %s (%s); will fall back to faster-whisper.", sub_file.name, exc)

    # 4. Automatic local transcription fallback via faster-whisper if subtitles failed or unavailable
    if not cues:
        if report:
            report(25, "Subtitles unavailable/rate-limited (429); transcribing audio with faster-whisper...")
        logger.info("Falling back to faster-whisper transcription for %s", url)
        cues = _transcribe_with_faster_whisper(source_video, work_dir)

    return source_video, cues, info


def _format_transcript_for_gemini(cues: list[SubtitleCue]) -> str:
    lines = [f"[{cue.start:.1f}s - {cue.end:.1f}s] {cue.text}" for cue in cues]
    transcript = "\n".join(lines)
    # Safety cap to stay comfortably within prompt limits for ultra-long streams
    max_chars = 180_000
    if len(transcript) > max_chars:
        transcript = transcript[:max_chars] + "\n...[transcript truncated]..."
    return transcript


def _select_viral_clips_with_gemini(
    api_key: str,
    video_title: str,
    video_duration: float,
    cues: list[SubtitleCue],
    num_clips: int,
    clip_duration: int,
) -> list[ViralClipIdea]:
    """Ask gemini-2.5-flash to pick the top N viral clips matching clip_duration."""
    client = create_genai_client(api_key)
    transcript = _format_transcript_for_gemini(cues)

    prompt = (
        f"You are an expert short-form viral video editor (YouTube Shorts, Reels, TikTok).\n"
        f"Analyze the timestamped transcript below for the video titled: {video_title!r} "
        f"(total duration: {video_duration:.1f} seconds).\n\n"
        f"Task:\n"
        f"- Find the top {num_clips} most viral, high-retention, standalone engaging moments.\n"
        f"- Each clip MUST be approximately {clip_duration} seconds long "
        f"(acceptable range: {max(10, clip_duration - 10)}s to {clip_duration + 12}s), "
        f"and MUST start and end on natural sentence boundaries.\n"
        f"- Clips must NOT overlap with each other.\n"
        f"- `start_time` and `end_time` MUST be numeric seconds within [0, {video_duration:.1f}].\n"
        f"- `viral_score` must be an integer 1-100.\n"
        f"- Return strict JSON matching the schema with keys: start_time, end_time, viral_score, title, reason.\n\n"
        f"TRANSCRIPT:\n{transcript}"
    )

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ViralClipsResponse,
            temperature=0.4,
        ),
    )

    raw_data = parse_gemini_json(response.text)
    if isinstance(raw_data, list):
        raw_clips = raw_data
    elif isinstance(raw_data, dict):
        raw_clips = raw_data.get("clips", [])
    else:
        raise RuntimeError("Unexpected JSON structure returned by Gemini.")

    validated: list[ViralClipIdea] = []
    for item in raw_clips:
        start = _parse_timestamp_to_seconds(item["start_time"])
        end = _parse_timestamp_to_seconds(item["end_time"])
        start = max(0.0, min(start, max(0.0, video_duration - 5.0)))
        end = max(start + 5.0, min(end, video_duration))

        # Keep duration reasonable if Gemini drifted widely
        max_allowed = min(video_duration - start, max(float(clip_duration) * 1.5, float(clip_duration) + 15.0))
        if (end - start) > max_allowed:
            end = start + max_allowed

        score = int(max(1, min(100, int(item.get("viral_score", 75)))))
        validated.append(
            ViralClipIdea(
                start_time=round(start, 2),
                end_time=round(end, 2),
                viral_score=score,
                title=str(item.get("title") or "Viral Clip").strip(),
                reason=str(item.get("reason") or "High-engagement moment.").strip(),
            )
        )

    if not validated:
        raise RuntimeError("Gemini did not return any valid clip timestamps.")

    validated.sort(key=lambda c: c.viral_score, reverse=True)
    return validated[:num_clips]


def _build_clip_srt(
    all_cues: list[SubtitleCue],
    start_time: float,
    end_time: float,
    srt_path: Path,
    aspect_ratio: AspectRatio,
) -> bool:
    """Create a clip-relative SRT file and return True if at least one caption exists."""
    clip_duration = end_time - start_time
    max_words = 4 if aspect_ratio == "9:16" else 7
    max_chars = 26 if aspect_ratio == "9:16" else 44

    relative_cues: list[SubtitleCue] = []
    for cue in all_cues:
        if cue.end <= start_time or cue.start >= end_time:
            continue
        rel_start = max(0.0, cue.start - start_time)
        rel_end = min(clip_duration, cue.end - start_time)
        if rel_end - rel_start < 0.15:
            continue
        relative_cues.extend(
            expand_cue_into_chunks(
                start=rel_start,
                end=rel_end,
                text=cue.text,
                max_words=max_words,
                max_chars=max_chars,
            )
        )

    if not relative_cues:
        return False

    write_srt_file(relative_cues, srt_path)
    return True


def _render_clip_with_ffmpeg(
    source_video: Path,
    output_path: Path,
    clip_dir: Path,
    start_time: float,
    end_time: float,
    aspect_ratio: AspectRatio,
    has_subtitles: bool,
    srt_filename: str,
) -> None:
    """Cut clip accurately, convert aspect ratio (with Gaussian-blurred bg for 9:16), and burn captions."""
    clip_duration = end_time - start_time
    force_style = build_subtitle_force_style(aspect_ratio)
    subtitle_filter = f",subtitles={srt_filename}:force_style='{force_style}'" if has_subtitles else ""

    if aspect_ratio == "9:16":
        filter_complex = (
            "[0:v]split=2[bg_src][fg_src];"
            "[bg_src]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=25,setsar=1[bg];"
            "[fg_src]scale=1080:1920:force_original_aspect_ratio=decrease,setsar=1[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p{subtitle_filter}[v]"
        )
    else:
        filter_complex = (
            "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,"
            f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p{subtitle_filter}[v]"
        )

    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start_time:.3f}",
        "-i",
        str(source_video.resolve()),
        "-t",
        f"{clip_duration:.3f}",
        "-filter_complex",
        filter_complex,
        "-map",
        "[v]",
        "-map",
        "0:a?",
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
    run_command(cmd, cwd=clip_dir)


def generate_viral_clips(
    url: str,
    api_key: str,
    num_clips: int = 3,
    clip_duration: int = 45,
    aspect_ratio: AspectRatio = "9:16",
    cookies_txt: str | None = None,
    job_id: str | None = None,
    progress_callback: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """End-to-end pipeline: download YouTube video + subs, find top viral clips, render & burn captions."""
    def report(pct: int, msg: str) -> None:
        if progress_callback:
            progress_callback(pct, msg)

    resolved_job_id = job_id or f"clip_{uuid.uuid4().hex[:12]}"
    work_dir = TEMP_DIR / resolved_job_id
    out_dir = OUTPUTS_DIR / resolved_job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        report(5, "Fetching YouTube video metadata...")
        cookies_path = _write_cookies_file(cookies_txt, work_dir)
        source_video, cues, info = _download_video_and_subtitles(
            url,
            work_dir,
            cookies_path,
            report=report,
        )

        video_title = info.get("title") or "YouTube Video"
        video_duration = float(info.get("duration") or 0)
        if video_duration <= 0:
            video_duration = get_media_duration(source_video)

        report(35, f"Analyzing transcript with {GEMINI_MODEL} for top {num_clips} viral moments...")
        selected_clips = _select_viral_clips_with_gemini(
            api_key=api_key,
            video_title=video_title,
            video_duration=video_duration,
            cues=cues,
            num_clips=num_clips,
            clip_duration=clip_duration,
        )

        rendered_clips: list[dict[str, Any]] = []
        total = len(selected_clips)

        for idx, clip in enumerate(selected_clips, start=1):
            pct = 45 + int(((idx - 1) / max(1, total)) * 50)
            report(pct, f"Rendering clip {idx}/{total}: {clip.title}...")

            clip_work_dir = work_dir / f"clip_{idx}"
            clip_work_dir.mkdir(parents=True, exist_ok=True)
            srt_filename = "subs.srt"
            srt_path = clip_work_dir / srt_filename

            has_subs = _build_clip_srt(
                all_cues=cues,
                start_time=clip.start_time,
                end_time=clip.end_time,
                srt_path=srt_path,
                aspect_ratio=aspect_ratio,
            )

            filename = f"clip_{idx}_{_slugify(clip.title)}.mp4"
            output_path = out_dir / filename

            _render_clip_with_ffmpeg(
                source_video=source_video,
                output_path=output_path,
                clip_dir=clip_work_dir,
                start_time=clip.start_time,
                end_time=clip.end_time,
                aspect_ratio=aspect_ratio,
                has_subtitles=has_subs,
                srt_filename=srt_filename,
            )

            rendered_clips.append(
                {
                    "index": idx,
                    "title": clip.title,
                    "reason": clip.reason,
                    "viral_score": clip.viral_score,
                    "start_time": clip.start_time,
                    "end_time": clip.end_time,
                    "duration": round(clip.end_time - clip.start_time, 2),
                    "aspect_ratio": aspect_ratio,
                    "filename": filename,
                    "url": f"/outputs/{resolved_job_id}/{filename}",
                }
            )

        report(100, f"Completed {len(rendered_clips)} viral clip(s).")
        return {
            "job_id": resolved_job_id,
            "source_title": video_title,
            "source_duration": round(video_duration, 2),
            "aspect_ratio": aspect_ratio,
            "clips": rendered_clips,
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
