"""Shared media, FFmpeg, subtitle, and Gemini utilities for AI Video Studio."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Literal

import yt_dlp
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

logger = logging.getLogger(__name__)

AspectRatio = Literal["9:16", "16:9"]

BACKEND_DIR = Path(__file__).resolve().parent.parent
OUTPUTS_DIR = BACKEND_DIR / "outputs"
TEMP_DIR = BACKEND_DIR / "temp"

OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)

GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
)

FLEXIBLE_VIDEO_FORMAT = "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b"
YTDLP_CLIENT_STRATEGIES: tuple[tuple[dict[str, dict[str, list[str]]] | None, str], ...] = (
    ({"youtube": {"player_client": ["android", "web"]}}, FLEXIBLE_VIDEO_FORMAT),
    ({"youtube": {"player_client": ["web", "tv"]}}, FLEXIBLE_VIDEO_FORMAT),
    (None, FLEXIBLE_VIDEO_FORMAT),
    (None, "b/bv*+ba/best"),
)


@dataclass(frozen=True)
class SubtitleCue:
    """Single timed subtitle entry in seconds."""

    start: float
    end: float
    text: str


def check_media_binaries() -> dict[str, bool]:
    """Check whether ffmpeg and ffprobe executables are available in PATH."""
    return {
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
    }


def run_command(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run a subprocess command synchronously and raise RuntimeError with stderr on failure."""
    result = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        stderr_tail = (result.stderr or "").strip()[-1500:]
        stdout_tail = (result.stdout or "").strip()[-500:]
        detail = stderr_tail or stdout_tail or f"Exit code {result.returncode}"
        raise RuntimeError(f"Command failed ({cmd[0]}): {detail}")
    return result


def get_media_duration(file_path: Path) -> float:
    """Measure exact media duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(file_path),
    ]
    result = run_command(cmd)
    raw_value = result.stdout.strip()
    try:
        duration = float(raw_value)
    except ValueError as exc:
        raise RuntimeError(f"Could not parse duration from ffprobe output: {raw_value!r}") from exc
    if duration <= 0:
        raise RuntimeError(f"Invalid media duration ({duration}s) for {file_path.name}")
    return duration


def get_target_dimensions(aspect_ratio: AspectRatio) -> tuple[int, int]:
    """Return output (width, height) pixels for the requested aspect ratio."""
    if aspect_ratio == "9:16":
        return 1080, 1920
    if aspect_ratio == "16:9":
        return 1920, 1080
    raise ValueError(f"Unsupported aspect_ratio: {aspect_ratio!r}. Expected '9:16' or '16:9'.")


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as an SRT timestamp (HH:MM:SS,mmm)."""
    clamped = max(0.0, seconds)
    total_ms = int(round(clamped * 1000))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, ms = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def split_text_into_caption_chunks(
    text: str,
    max_words: int = 5,
    max_chars: int = 34,
) -> list[str]:
    """Split text into short, readable caption chunks for bottom-center burning."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []

    words = cleaned.split(" ")
    chunks: list[str] = []
    current_words: list[str] = []

    for word in words:
        candidate = " ".join([*current_words, word])
        if current_words and (len(current_words) >= max_words or len(candidate) > max_chars):
            chunks.append(" ".join(current_words))
            current_words = [word]
        else:
            current_words.append(word)

    if current_words:
        chunks.append(" ".join(current_words))

    return chunks


def expand_cue_into_chunks(
    start: float,
    end: float,
    text: str,
    max_words: int = 5,
    max_chars: int = 34,
) -> list[SubtitleCue]:
    """Split a single timed cue into proportional shorter caption cues."""
    if end <= start:
        return []

    chunks = split_text_into_caption_chunks(text, max_words=max_words, max_chars=max_chars)
    if not chunks:
        return []
    if len(chunks) == 1:
        return [SubtitleCue(start=start, end=end, text=chunks[0])]

    total_chars = sum(max(1, len(chunk)) for chunk in chunks)
    total_duration = end - start
    cursor = start
    result: list[SubtitleCue] = []

    for idx, chunk in enumerate(chunks):
        if idx == len(chunks) - 1:
            chunk_end = end
        else:
            share = max(1, len(chunk)) / total_chars
            chunk_end = min(end, cursor + total_duration * share)
        if chunk_end > cursor + 0.05:
            result.append(SubtitleCue(start=cursor, end=chunk_end, text=chunk))
            cursor = chunk_end

    return result


def sanitize_srt_text(text: str) -> str:
    """Clean subtitle text so special characters never break SRT or libass parsing."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return ""
    # Prevent SRT cue delimiter confusion and ASS/HTML tag misinterpretation in libass
    cleaned = cleaned.replace("-->", "->")
    cleaned = re.sub(r"\{\\[^}]*\}", "", cleaned)
    cleaned = cleaned.replace("{", "(").replace("}", ")")
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def write_srt_file(cues: Iterable[SubtitleCue], srt_path: Path) -> Path:
    """Write SubtitleCue items to a UTF-8 SRT file."""
    lines: list[str] = []
    index = 1
    for cue in cues:
        clean_text = sanitize_srt_text(cue.text)
        if not clean_text or (cue.end - cue.start) < 0.02:
            continue
        lines.append(str(index))
        lines.append(f"{format_srt_timestamp(cue.start)} --> {format_srt_timestamp(cue.end)}")
        lines.append(clean_text)
        lines.append("")
        index += 1

    srt_path.write_text("\n".join(lines), encoding="utf-8")
    return srt_path


def build_subtitle_force_style(aspect_ratio: AspectRatio) -> str:
    """Return ASS force_style string for bold white captions with black outline at bottom-center.

    Note: libass assumes PlayResX=384, PlayResY=288 for SRT files without an ASS header.
    Font sizes and margins are tuned relative to that virtual canvas so text remains crisp
    and within safe margins on both 9:16 and 16:9 outputs.
    """
    if aspect_ratio == "9:16":
        font_size = 14
        margin_v = 48
        margin_lr = 16
        outline = 2.0
    else:
        font_size = 18
        margin_v = 24
        margin_lr = 24
        outline = 2.5

    return (
        f"FontName=Arial,"
        f"FontSize={font_size},"
        f"Bold=1,"
        f"PrimaryColour=&H00FFFFFF,"
        f"OutlineColour=&H00000000,"
        f"BackColour=&H80000000,"
        f"BorderStyle=1,"
        f"Outline={outline},"
        f"Shadow=1,"
        f"Alignment=2,"
        f"MarginL={margin_lr},"
        f"MarginR={margin_lr},"
        f"MarginV={margin_v}"
    )


def create_genai_client(api_key: str) -> genai.Client:
    """Validate and create a google-genai client."""
    cleaned = (api_key or "").strip()
    if not cleaned:
        raise ValueError("Missing Gemini API key in X-Gemini-Key header.")
    return genai.Client(api_key=cleaned)


def _is_model_not_found_error(exc: Exception) -> bool:
    """Detect HTTP 404 / NOT_FOUND model unavailability errors from google-genai."""
    if isinstance(exc, genai_errors.APIError) and getattr(exc, "code", None) == 404:
        return True
    if getattr(exc, "code", None) == 404 or getattr(exc, "status_code", None) == 404:
        return True
    msg = str(exc).lower()
    return "404" in msg and ("not found" in msg or "not_found" in msg or "is not supported" in msg)


def generate_content_with_fallback(
    client: genai.Client,
    contents: str,
    config: types.GenerateContentConfig,
    models: Iterable[str] = GEMINI_FALLBACK_MODELS,
) -> tuple[Any, str]:
    """Call Gemini generate_content, automatically falling back if a model returns 404."""
    model_list = tuple(models)
    last_exc: Exception | None = None

    for idx, model_name in enumerate(model_list):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
            return response, model_name
        except Exception as exc:
            last_exc = exc
            has_next = idx < len(model_list) - 1
            if has_next and _is_model_not_found_error(exc):
                logger.warning(
                    "Gemini model %r returned 404/unavailable (%s); falling back to %r.",
                    model_name,
                    exc,
                    model_list[idx + 1],
                )
                continue
            raise

    assert last_exc is not None
    raise last_exc


def ytdlp_extract_info_with_fallback(
    url: str,
    base_opts: dict[str, Any],
    cookies_path: Path | None = None,
    download: bool = False,
) -> dict[str, Any]:
    """Extract YouTube info via yt-dlp with safe extractor client fallbacks."""
    client_options: tuple[dict[str, dict[str, list[str]]] | None, ...] = (
        {"youtube": {"player_client": ["android", "web"]}},
        {"youtube": {"player_client": ["web", "tv"]}},
        None,
    )
    last_exc: Exception | None = None

    for idx, extractor_args in enumerate(client_options):
        opts = dict(base_opts)
        if extractor_args is not None:
            opts["extractor_args"] = extractor_args
        else:
            opts.pop("extractor_args", None)
        if cookies_path:
            opts["cookiefile"] = str(cookies_path)

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=download)
            if info:
                return info
            raise RuntimeError("yt-dlp returned empty metadata.")
        except Exception as exc:
            last_exc = exc
            if idx < len(client_options) - 1:
                logger.warning("yt-dlp metadata attempt %d failed (%s); trying fallback client.", idx + 1, exc)
                continue
            raise

    assert last_exc is not None
    raise last_exc


def ytdlp_download_with_fallback(
    target: str,
    base_opts: dict[str, Any],
    cookies_path: Path | None = None,
) -> None:
    """Download video via yt-dlp using flexible format chain and extractor client fallbacks."""
    last_exc: Exception | None = None

    for idx, (extractor_args, fmt) in enumerate(YTDLP_CLIENT_STRATEGIES):
        opts = dict(base_opts)
        opts["format"] = fmt
        opts.setdefault("merge_output_format", "mp4")
        if extractor_args is not None:
            opts["extractor_args"] = extractor_args
        else:
            opts.pop("extractor_args", None)
        if cookies_path:
            opts["cookiefile"] = str(cookies_path)

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([target])
            return
        except Exception as exc:
            last_exc = exc
            if idx < len(YTDLP_CLIENT_STRATEGIES) - 1:
                logger.warning(
                    "yt-dlp download attempt %d (%s) failed (%s); trying next fallback.",
                    idx + 1,
                    fmt,
                    exc,
                )
                continue
            raise

    if last_exc is not None:
        raise last_exc


def parse_gemini_json(raw_text: str) -> Any:
    """Parse JSON returned by Gemini, stripping accidental markdown code fences if present."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)
