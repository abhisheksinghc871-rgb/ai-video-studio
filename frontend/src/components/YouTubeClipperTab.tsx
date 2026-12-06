"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Image from "next/image";
import {
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Clock,
  Cookie,
  Download,
  Flame,
  Link2,
  Loader2,
  Scissors,
  Sparkles,
  Youtube,
} from "lucide-react";
import {
  buildDownloadUrl,
  buildOutputUrl,
  downloadVideoFile,
  extractYouTubeVideoId,
  fetchYouTubeInfo,
  formatDuration,
  normalizeBackendUrl,
  pollJobUntilDone,
  startYouTubeClipJob,
} from "@/lib/api";
import type {
  AspectRatio,
  ConnectionStatus,
  YouTubeClipJobResult,
  YouTubeInfoResponse,
} from "@/types/studio";
import { AspectRatioCards } from "./AspectRatioCards";
import { JobProgressCard } from "./JobProgressCard";

interface YouTubeClipperTabProps {
  backendUrl: string;
  geminiKey: string;
  connectionStatus: ConnectionStatus;
}

const DURATION_OPTIONS = [30, 45, 60, 90] as const;
const CLIP_COUNT_OPTIONS = [1, 2, 3, 4, 5] as const;

export function YouTubeClipperTab({
  backendUrl,
  geminiKey,
  connectionStatus,
}: YouTubeClipperTabProps) {
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("9:16");
  const [clipDuration, setClipDuration] = useState<number>(45);
  const [numClips, setNumClips] = useState<number>(3);
  const [cookiesOpen, setCookiesOpen] = useState(false);
  const [cookiesTxt, setCookiesTxt] = useState("");

  const [videoInfo, setVideoInfo] = useState<YouTubeInfoResponse | null>(null);
  const [infoLoading, setInfoLoading] = useState(false);
  const [infoError, setInfoError] = useState<string | null>(null);

  const [isProcessing, setIsProcessing] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [progressMsg, setProgressMsg] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<YouTubeClipJobResult | null>(null);
  const [downloadingIdx, setDownloadingIdx] = useState<number | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const videoId = useMemo(() => extractYouTubeVideoId(youtubeUrl), [youtubeUrl]);
  const fallbackThumbUrl = videoId ? `https://i.ytimg.com/vi/${videoId}/hqdefault.jpg` : null;
  const previewThumbUrl = videoInfo?.thumbnail || fallbackThumbUrl;

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  // Automatically fetch rich metadata when a valid YouTube URL is entered & backend is connected
  useEffect(() => {
    if (!videoId || connectionStatus !== "connected" || !normalizeBackendUrl(backendUrl)) {
      setVideoInfo(null);
      setInfoError(null);
      return;
    }

    let cancelled = false;
    const timer = setTimeout(async () => {
      setInfoLoading(true);
      setInfoError(null);
      try {
        const info = await fetchYouTubeInfo(backendUrl, youtubeUrl, cookiesTxt);
        if (!cancelled) {
          setVideoInfo(info);
        }
      } catch (err) {
        if (!cancelled) {
          setVideoInfo(null);
          setInfoError(err instanceof Error ? err.message : "Could not fetch video details.");
        }
      } finally {
        if (!cancelled) {
          setInfoLoading(false);
        }
      }
    }, 550);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [videoId, youtubeUrl, backendUrl, connectionStatus, cookiesTxt]);

  async function handleGenerateClips() {
    setError(null);

    if (!normalizeBackendUrl(backendUrl)) {
      setError("Please enter your Colab Backend Server URL in the top settings bar.");
      return;
    }
    if (!geminiKey.trim()) {
      setError("Please paste your Gemini API Key in the top settings bar.");
      return;
    }
    if (!youtubeUrl.trim() || !videoId) {
      setError("Please enter a valid YouTube video or Shorts URL.");
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setIsProcessing(true);
    setProgress(2);
    setProgressMsg("Submitting YouTube clipping job...");
    setResult(null);

    try {
      const created = await startYouTubeClipJob(backendUrl, geminiKey, {
        url: youtubeUrl.trim(),
        num_clips: numClips,
        clip_duration: clipDuration,
        aspect_ratio: aspectRatio,
        cookies_txt: cookiesTxt.trim() ? cookiesTxt.trim() : null,
      });

      setJobId(created.job_id);
      setProgress(created.progress || 5);
      setProgressMsg(created.message || "Queued...");

      const completed = await pollJobUntilDone<YouTubeClipJobResult>(
        backendUrl,
        created.job_id,
        (job) => {
          setProgress(job.progress);
          setProgressMsg(job.message);
        },
        controller.signal
      );

      if (!completed.result) {
        throw new Error("Job completed without clip results.");
      }
      setResult(completed.result);
    } catch (err) {
      if (err instanceof Error && err.message === "Polling cancelled.") return;
      setError(err instanceof Error ? err.message : "Failed to generate clips.");
    } finally {
      setIsProcessing(false);
    }
  }

  function handleDownload(clipUrl: string, filename: string, index: number) {
    setDownloadingIdx(index);
    const directUrl = buildDownloadUrl(backendUrl, clipUrl);
    try {
      downloadVideoFile(directUrl, filename);
    } catch {
      window.open(directUrl, "_blank", "noopener,noreferrer");
    } finally {
      setTimeout(() => setDownloadingIdx(null), 600);
    }
  }

  return (
    <div className="space-y-8">
      {/* Main Studio Configuration Panel */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: URL + Preview + Cookies */}
        <div className="space-y-5 rounded-2xl border border-white/10 bg-[#0f1320]/90 p-5 sm:p-6 lg:col-span-7">
          <div>
            <label
              htmlFor="youtube-url-input"
              className="mb-2 flex items-center gap-2 text-sm font-semibold text-white"
            >
              <Youtube className="h-4 w-4 text-rose-400" />
              YouTube Video URL
            </label>
            <div className="relative">
              <Link2 className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                id="youtube-url-input"
                type="url"
                value={youtubeUrl}
                onChange={(e) => setYoutubeUrl(e.target.value)}
                disabled={isProcessing}
                placeholder="https://www.youtube.com/watch?v=..."
                className="w-full rounded-xl border border-white/10 bg-[#151a2c] py-3 pl-10 pr-4 text-sm text-white placeholder:text-slate-500 focus:border-violet-500/80 focus:outline-none focus:ring-2 focus:ring-violet-500/20 disabled:opacity-60"
              />
            </div>
          </div>

          {/* Automatic Thumbnail Preview */}
          <div className="overflow-hidden rounded-xl border border-white/10 bg-[#0a0d16]">
            {previewThumbUrl ? (
              <div className="flex flex-col sm:flex-row">
                <div className="relative aspect-video w-full shrink-0 bg-black sm:w-56">
                  <Image
                    src={previewThumbUrl}
                    alt={videoInfo?.title || "YouTube video thumbnail"}
                    fill
                    unoptimized
                    className="object-cover"
                  />
                  {videoInfo && videoInfo.duration > 0 && (
                    <span className="absolute bottom-2 right-2 rounded-md bg-black/80 px-1.5 py-0.5 font-mono text-[11px] font-medium text-white">
                      {formatDuration(videoInfo.duration)}
                    </span>
                  )}
                </div>
                <div className="flex flex-1 flex-col justify-between p-3.5">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="rounded-md bg-rose-500/15 px-2 py-0.5 text-[11px] font-medium text-rose-300">
                        YouTube Source
                      </span>
                      {infoLoading && (
                        <span className="inline-flex items-center gap-1 text-[11px] text-slate-400">
                          <Loader2 className="h-3 w-3 animate-spin" />
                          Fetching info...
                        </span>
                      )}
                    </div>
                    <h3 className="line-clamp-2 text-sm font-semibold text-white">
                      {videoInfo?.title || `Video ID: ${videoId}`}
                    </h3>
                    {videoInfo?.channel && (
                      <p className="text-xs text-slate-400">{videoInfo.channel}</p>
                    )}
                    {infoError && <p className="text-xs text-amber-400">{infoError}</p>}
                  </div>
                  {videoInfo && videoInfo.available_subtitles.length > 0 && (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <span className="text-[11px] text-slate-500">Captions:</span>
                      {videoInfo.available_subtitles.slice(0, 5).map((lang) => (
                        <span
                          key={lang}
                          className="rounded border border-white/10 bg-white/5 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                        >
                          {lang}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div className="flex h-32 flex-col items-center justify-center gap-2 px-4 text-center">
                <Youtube className="h-7 w-7 text-slate-600" />
                <p className="text-xs text-slate-500">
                  Paste any YouTube URL above for an instant thumbnail & caption preview.
                </p>
              </div>
            )}
          </div>

          {/* Expandable cookies.txt box */}
          <div className="rounded-xl border border-white/10 bg-[#131726]/80">
            <button
              type="button"
              onClick={() => setCookiesOpen((prev) => !prev)}
              className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-medium text-slate-300 transition hover:text-white"
            >
              <span className="flex items-center gap-2">
                <Cookie className="h-4 w-4 text-amber-400" />
                Advanced: Paste YouTube cookies.txt
                {cookiesTxt.trim() && (
                  <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] text-emerald-300">
                    Provided
                  </span>
                )}
              </span>
              {cookiesOpen ? (
                <ChevronUp className="h-4 w-4 text-slate-400" />
              ) : (
                <ChevronDown className="h-4 w-4 text-slate-400" />
              )}
            </button>

            {cookiesOpen && (
              <div className="border-t border-white/10 px-4 pb-4 pt-3">
                <p className="mb-2 text-[11px] text-slate-400">
                  Optional Netscape-format <code className="text-slate-200">cookies.txt</code> to
                  bypass YouTube bot/age checks on cloud Colab IPs.
                </p>
                <textarea
                  rows={4}
                  value={cookiesTxt}
                  onChange={(e) => setCookiesTxt(e.target.value)}
                  disabled={isProcessing}
                  placeholder="# Netscape HTTP Cookie File..."
                  className="w-full rounded-lg border border-white/10 bg-[#0b0e18] p-2.5 font-mono text-[11px] text-slate-200 placeholder:text-slate-600 focus:border-violet-500/70 focus:outline-none"
                />
              </div>
            )}
          </div>
        </div>

        {/* Right: Format & Clip Settings */}
        <div className="flex flex-col justify-between space-y-5 rounded-2xl border border-white/10 bg-[#0f1320]/90 p-5 sm:p-6 lg:col-span-5">
          <div className="space-y-5">
            <div>
              <label className="mb-2.5 block text-sm font-semibold text-white">
                Aspect Ratio
              </label>
              <AspectRatioCards
                value={aspectRatio}
                onChange={setAspectRatio}
                disabled={isProcessing}
              />
            </div>

            {/* Clip Duration Selector */}
            <div>
              <label className="mb-2.5 flex items-center gap-2 text-sm font-semibold text-white">
                <Clock className="h-4 w-4 text-cyan-400" />
                Target Clip Duration
              </label>
              <div className="grid grid-cols-4 gap-2">
                {DURATION_OPTIONS.map((sec) => {
                  const selected = clipDuration === sec;
                  return (
                    <button
                      key={sec}
                      type="button"
                      disabled={isProcessing}
                      onClick={() => setClipDuration(sec)}
                      className={`rounded-xl border py-2.5 text-sm font-semibold transition ${
                        selected
                          ? "border-violet-500 bg-violet-500/20 text-white"
                          : "border-white/10 bg-[#151a2c] text-slate-300 hover:border-white/20 hover:text-white"
                      } disabled:opacity-60`}
                    >
                      {sec}s
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Number of Clips Selector */}
            <div>
              <label className="mb-2.5 flex items-center gap-2 text-sm font-semibold text-white">
                <Scissors className="h-4 w-4 text-violet-400" />
                Number of Viral Clips
              </label>
              <div className="grid grid-cols-5 gap-2">
                {CLIP_COUNT_OPTIONS.map((count) => {
                  const selected = numClips === count;
                  return (
                    <button
                      key={count}
                      type="button"
                      disabled={isProcessing}
                      onClick={() => setNumClips(count)}
                      className={`rounded-xl border py-2.5 text-sm font-semibold transition ${
                        selected
                          ? "border-violet-500 bg-violet-500/20 text-white"
                          : "border-white/10 bg-[#151a2c] text-slate-300 hover:border-white/20 hover:text-white"
                      } disabled:opacity-60`}
                    >
                      {count}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="space-y-3 pt-2">
            {error && (
              <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="button"
              disabled={isProcessing}
              onClick={handleGenerateClips}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 via-indigo-600 to-cyan-500 px-5 py-3.5 text-sm font-bold text-white shadow-glow transition hover:brightness-110 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isProcessing ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Extracting & Rendering Clips...
                </>
              ) : (
                <>
                  <Sparkles className="h-4 w-4" />
                  Find & Render {numClips} Viral Clip{numClips > 1 ? "s" : ""}
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {/* Animated Progress Indicator */}
      {isProcessing && (
        <JobProgressCard
          title="YouTube Viral Clipper Pipeline"
          progress={progress}
          message={progressMsg}
          jobId={jobId}
        />
      )}

      {/* Results Grid */}
      {result && result.clips.length > 0 && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-lg font-bold text-white">
                Generated Viral Clips ({result.clips.length})
              </h2>
              <p className="text-xs text-slate-400">
                Source: {result.source_title} • {result.aspect_ratio} • Burned Captions • No Watermark
              </p>
            </div>
          </div>

          <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
            {result.clips.map((clip) => {
              const videoSrc = buildOutputUrl(backendUrl, clip.url);
              const scoreColor =
                clip.viral_score >= 85
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : clip.viral_score >= 70
                    ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
                    : "border-violet-500/40 bg-violet-500/15 text-violet-300";

              return (
                <article
                  key={`${clip.index}-${clip.filename}`}
                  className="flex flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#0f1320] transition hover:border-white/20"
                >
                  <div className="relative bg-black">
                    <video
                      src={videoSrc}
                      controls
                      playsInline
                      preload="metadata"
                      className={`w-full bg-black object-contain ${
                        clip.aspect_ratio === "9:16" ? "aspect-[9/16] max-h-[440px]" : "aspect-video"
                      }`}
                    />
                    <div className="pointer-events-none absolute left-3 top-3 flex items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-bold backdrop-blur-md ${scoreColor}`}
                      >
                        <Flame className="h-3.5 w-3.5" />
                        {clip.viral_score}/100
                      </span>
                    </div>
                    <span className="pointer-events-none absolute right-3 top-3 rounded-md bg-black/75 px-2 py-1 font-mono text-[11px] font-medium text-slate-200 backdrop-blur-md">
                      {formatDuration(clip.start_time)} – {formatDuration(clip.end_time)}
                    </span>
                  </div>

                  <div className="flex flex-1 flex-col justify-between gap-4 p-4">
                    <div className="space-y-1.5">
                      <h3 className="text-sm font-bold leading-snug text-white">
                        #{clip.index} {clip.title}
                      </h3>
                      <p className="line-clamp-3 text-xs leading-relaxed text-slate-400">
                        {clip.reason}
                      </p>
                    </div>

                    <button
                      type="button"
                      disabled={downloadingIdx === clip.index}
                      onClick={() => handleDownload(clip.url, clip.filename, clip.index)}
                      className="flex w-full items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/5 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-white/10 disabled:opacity-60"
                    >
                      {downloadingIdx === clip.index ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin" />
                          Downloading MP4...
                        </>
                      ) : (
                        <>
                          <Download className="h-4 w-4 text-cyan-400" />
                          Download HD MP4 ({Math.round(clip.duration)}s)
                        </>
                      )}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
