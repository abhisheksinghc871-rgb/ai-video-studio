"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Clock,
  Download,
  Film,
  Image as ImageIcon,
  Loader2,
  Mic,
  Sparkles,
  Video,
  Wand2,
} from "lucide-react";
import {
  buildOutputUrl,
  downloadVideoFile,
  formatDuration,
  normalizeBackendUrl,
  pollJobUntilDone,
  startPromptVideoJob,
} from "@/lib/api";
import type {
  AspectRatio,
  ConnectionStatus,
  PromptVideoJobResult,
  VisualMode,
  VoicePreset,
} from "@/types/studio";
import { AspectRatioCards } from "./AspectRatioCards";
import { JobProgressCard } from "./JobProgressCard";

interface PromptVideoTabProps {
  backendUrl: string;
  geminiKey: string;
  connectionStatus: ConnectionStatus;
}

const SAMPLE_PROMPTS: { label: string; prompt: string; suggestedVoice?: string }[] = [
  {
    label: "Black Hole Mystery (EN)",
    prompt:
      "Explain what actually happens if you fall into a supermassive black hole, covering spaghettification, time dilation, and Hawking radiation in cinematic storytelling style.",
    suggestedVoice: "en-US-ChristopherNeural",
  },
  {
    label: "Ancient Indian Science (HI)",
    prompt:
      "प्राचीन भारत के 5 ऐसे वैज्ञानिक आविष्कार जिन्होंने पूरी दुनिया को बदल दिया — शून्य, आयुर्वेद, प्लास्टिक सर्जरी और खगोल विज्ञान की रोचक कहानी।",
    suggestedVoice: "hi-IN-MadhurNeural",
  },
  {
    label: "Dopamine Detox Guide (EN)",
    prompt:
      "Why modern short-form scrolling hijacks your brain's dopamine system and a realistic 7-day reset protocol to regain deep focus and motivation.",
    suggestedVoice: "en-US-JennyNeural",
  },
  {
    label: "Wealth Mindset Story (HI)",
    prompt:
      "एक आम इंसान और अमीर सोच वाले इंसान की 5 सबसे बड़ी आदतें जो 5 साल में पूरी जिंदगी बदल देती हैं — प्रेरणादायक और प्रैक्टिकल गाइड।",
    suggestedVoice: "hi-IN-SwaraNeural",
  },
];

const VOICE_OPTIONS: VoicePreset[] = [
  {
    id: "hi-IN-MadhurNeural",
    label: "Hindi Male - Madhur",
    language: "hi-IN",
    badge: "Hindi",
  },
  {
    id: "hi-IN-SwaraNeural",
    label: "Hindi Female - Swara",
    language: "hi-IN",
    badge: "Hindi",
  },
  {
    id: "en-US-ChristopherNeural",
    label: "English Male - Christopher",
    language: "en-US",
    badge: "English",
  },
  {
    id: "en-US-JennyNeural",
    label: "English Female - Jenny",
    language: "en-US",
    badge: "English",
  },
];

const DURATION_PRESETS = [0.5, 1, 2, 3, 5, 10] as const;

export function PromptVideoTab({
  backendUrl,
  geminiKey,
  connectionStatus,
}: PromptVideoTabProps) {
  const [prompt, setPrompt] = useState("");
  const [durationMinutes, setDurationMinutes] = useState<number>(1.0);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("9:16");
  const [voice, setVoice] = useState<string>("en-US-ChristopherNeural");
  const [visualMode, setVisualMode] = useState<VisualMode>("ai_images");

  const [isProcessing, setIsProcessing] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [progressMsg, setProgressMsg] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PromptVideoJobResult | null>(null);
  const [isDownloading, setIsDownloading] = useState(false);
  const [scenesExpanded, setScenesExpanded] = useState(false);

  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const estimatedWords = Math.round(durationMinutes * 135);
  const estimatedScenes = Math.max(3, Math.round((durationMinutes * 60) / 9.5));

  async function handleGenerateVideo() {
    setError(null);

    if (!normalizeBackendUrl(backendUrl)) {
      setError("Please enter your Colab Backend Server URL in the top settings bar.");
      return;
    }
    if (!geminiKey.trim()) {
      setError("Please paste your Gemini API Key in the top settings bar.");
      return;
    }
    if (prompt.trim().length < 3) {
      setError("Please enter a topic or video prompt.");
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setIsProcessing(true);
    setProgress(2);
    setProgressMsg("Submitting prompt-to-video job...");
    setResult(null);

    try {
      const created = await startPromptVideoJob(backendUrl, geminiKey, {
        prompt: prompt.trim(),
        duration_minutes: durationMinutes,
        aspect_ratio: aspectRatio,
        voice,
        visual_mode: visualMode,
      });

      setJobId(created.job_id);
      setProgress(created.progress || 5);
      setProgressMsg(created.message || "Queued...");

      const completed = await pollJobUntilDone<PromptVideoJobResult>(
        backendUrl,
        created.job_id,
        (job) => {
          setProgress(job.progress);
          setProgressMsg(job.message);
        },
        controller.signal
      );

      if (!completed.result) {
        throw new Error("Job completed without video output.");
      }
      setResult(completed.result);
    } catch (err) {
      if (err instanceof Error && err.message === "Polling cancelled.") return;
      setError(err instanceof Error ? err.message : "Failed to generate video.");
    } finally {
      setIsProcessing(false);
    }
  }

  async function handleDownload() {
    if (!result) return;
    setIsDownloading(true);
    const fullUrl = buildOutputUrl(backendUrl, result.url);
    try {
      await downloadVideoFile(fullUrl, result.filename);
    } catch {
      window.open(fullUrl, "_blank", "noopener,noreferrer");
    } finally {
      setIsDownloading(false);
    }
  }

  const videoSrc = result ? buildOutputUrl(backendUrl, result.url) : null;

  return (
    <div className="space-y-8">
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: Prompt + Duration + Sample Ideas */}
        <div className="space-y-5 rounded-2xl border border-white/10 bg-[#0f1320]/90 p-5 sm:p-6 lg:col-span-7">
          <div>
            <div className="mb-2 flex items-center justify-between">
              <label
                htmlFor="video-prompt-textarea"
                className="flex items-center gap-2 text-sm font-semibold text-white"
              >
                <Wand2 className="h-4 w-4 text-violet-400" />
                Video Prompt or Topic
              </label>
              <span className="font-mono text-[11px] text-slate-500">
                {prompt.length}/4000
              </span>
            </div>
            <textarea
              id="video-prompt-textarea"
              rows={5}
              maxLength={4000}
              disabled={isProcessing}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="Describe your video idea, story, or documentary topic in detail..."
              className="w-full resize-y rounded-xl border border-white/10 bg-[#151a2c] p-3.5 text-sm leading-relaxed text-white placeholder:text-slate-500 focus:border-violet-500/80 focus:outline-none focus:ring-2 focus:ring-violet-500/20 disabled:opacity-60"
            />
          </div>

          {/* Sample Prompt Ideas */}
          <div>
            <div className="mb-2 text-xs font-medium text-slate-400">
              Try a sample prompt idea:
            </div>
            <div className="flex flex-wrap gap-2">
              {SAMPLE_PROMPTS.map((sample) => (
                <button
                  key={sample.label}
                  type="button"
                  disabled={isProcessing}
                  onClick={() => {
                    setPrompt(sample.prompt);
                    if (sample.suggestedVoice) {
                      setVoice(sample.suggestedVoice);
                    }
                  }}
                  className="rounded-lg border border-white/10 bg-[#151a2c] px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:border-violet-500/50 hover:bg-violet-500/10 hover:text-white disabled:opacity-60"
                >
                  {sample.label}
                </button>
              ))}
            </div>
          </div>

          {/* Target Duration Selector (0.5m to 10m) */}
          <div className="rounded-xl border border-white/10 bg-[#131726]/90 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <label
                htmlFor="duration-slider"
                className="flex items-center gap-2 text-sm font-semibold text-white"
              >
                <Clock className="h-4 w-4 text-cyan-400" />
                Target Duration
              </label>
              <div className="flex items-center gap-2">
                <span className="rounded-lg bg-violet-500/20 px-2.5 py-1 font-mono text-xs font-bold text-violet-300">
                  {durationMinutes} {durationMinutes === 1 ? "min" : "mins"}
                </span>
                <span className="text-[11px] text-slate-400">
                  ~{estimatedWords} words • ~{estimatedScenes} scenes
                </span>
              </div>
            </div>

            <input
              id="duration-slider"
              type="range"
              min={0.5}
              max={10}
              step={0.5}
              disabled={isProcessing}
              value={durationMinutes}
              onChange={(e) => setDurationMinutes(parseFloat(e.target.value))}
              className="mb-3 h-2 w-full cursor-pointer appearance-none rounded-lg bg-white/10 accent-violet-500 disabled:cursor-not-allowed"
            />

            <div className="grid grid-cols-6 gap-1.5">
              {DURATION_PRESETS.map((preset) => {
                const selected = durationMinutes === preset;
                return (
                  <button
                    key={preset}
                    type="button"
                    disabled={isProcessing}
                    onClick={() => setDurationMinutes(preset)}
                    className={`rounded-lg border py-1.5 font-mono text-xs font-semibold transition ${
                      selected
                        ? "border-violet-500 bg-violet-500/20 text-white"
                        : "border-white/10 bg-[#151a2c] text-slate-400 hover:border-white/20 hover:text-white"
                    } disabled:opacity-60`}
                  >
                    {preset}m
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* Right: Aspect Ratio, Voice, Visual Style & Generate */}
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

            {/* Voice Selector */}
            <div>
              <label
                htmlFor="voice-select"
                className="mb-2.5 flex items-center gap-2 text-sm font-semibold text-white"
              >
                <Mic className="h-4 w-4 text-emerald-400" />
                AI Voiceover (Edge-TTS Neural)
              </label>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-1">
                {VOICE_OPTIONS.map((v) => {
                  const selected = voice === v.id;
                  return (
                    <button
                      key={v.id}
                      type="button"
                      disabled={isProcessing}
                      onClick={() => setVoice(v.id)}
                      className={`flex items-center justify-between rounded-xl border px-3.5 py-2.5 text-left transition ${
                        selected
                          ? "border-violet-500/80 bg-violet-500/15 text-white"
                          : "border-white/10 bg-[#151a2c] text-slate-300 hover:border-white/20 hover:text-white"
                      } disabled:opacity-60`}
                    >
                      <span className="text-xs font-semibold">{v.label}</span>
                      <span className="rounded-md border border-white/10 bg-white/5 px-2 py-0.5 text-[10px] font-medium text-slate-300">
                        {v.badge}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Visual Style Selector */}
            <div>
              <label className="mb-2.5 block text-sm font-semibold text-white">
                Visual Style
              </label>
              <div className="grid grid-cols-2 gap-3">
                <button
                  type="button"
                  disabled={isProcessing}
                  onClick={() => setVisualMode("ai_images")}
                  className={`flex flex-col gap-1.5 rounded-xl border p-3.5 text-left transition ${
                    visualMode === "ai_images"
                      ? "border-violet-500/80 bg-violet-500/15"
                      : "border-white/10 bg-[#151a2c] hover:border-white/20"
                  } disabled:opacity-60`}
                >
                  <ImageIcon
                    className={`h-5 w-5 ${
                      visualMode === "ai_images" ? "text-violet-300" : "text-slate-400"
                    }`}
                  />
                  <span className="text-xs font-semibold text-white">
                    AI Generated Art + Motion
                  </span>
                  <span className="text-[11px] text-slate-400">
                    Pollinations HD + Ken Burns
                  </span>
                </button>

                <button
                  type="button"
                  disabled={isProcessing}
                  onClick={() => setVisualMode("stock_video")}
                  className={`flex flex-col gap-1.5 rounded-xl border p-3.5 text-left transition ${
                    visualMode === "stock_video"
                      ? "border-violet-500/80 bg-violet-500/15"
                      : "border-white/10 bg-[#151a2c] hover:border-white/20"
                  } disabled:opacity-60`}
                >
                  <Video
                    className={`h-5 w-5 ${
                      visualMode === "stock_video" ? "text-cyan-300" : "text-slate-400"
                    }`}
                  />
                  <span className="text-xs font-semibold text-white">
                    HD Stock Videos
                  </span>
                  <span className="text-[11px] text-slate-400">
                    Zero-key HD clips + fallback
                  </span>
                </button>
              </div>
            </div>
          </div>

          <div className="space-y-3 pt-1">
            {connectionStatus === "disconnected" && !error && (
              <p className="text-[11px] text-amber-300/90">
                Backend appears disconnected. Check your Colab URL above before generating.
              </p>
            )}

            {error && (
              <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="button"
              disabled={isProcessing}
              onClick={handleGenerateVideo}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 via-indigo-600 to-cyan-500 px-5 py-3.5 text-sm font-bold text-white shadow-glow transition hover:brightness-110 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isProcessing ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Rendering AI Video...
                </>
              ) : (
                <>
                  <Sparkles className="h-4 w-4" />
                  Generate {durationMinutes}m Zero-Watermark Video
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {/* Progress */}
      {isProcessing && (
        <JobProgressCard
          title="Prompt-to-Video Studio Pipeline"
          progress={progress}
          message={progressMsg}
          jobId={jobId}
        />
      )}

      {/* Full-Width Video Player Preview */}
      {result && videoSrc && (
        <section className="overflow-hidden rounded-2xl border border-white/10 bg-[#0f1320]">
          <div className="flex flex-col gap-4 border-b border-white/10 p-5 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <div className="mb-1 flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                  <Film className="h-3 w-3" />
                  Ready to Publish
                </span>
                <span className="rounded-md bg-white/5 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                  {result.aspect_ratio} • {formatDuration(result.duration)} • {result.scene_count} scenes
                </span>
              </div>
              <h2 className="text-lg font-bold text-white">{result.title}</h2>
            </div>

            <button
              type="button"
              disabled={isDownloading}
              onClick={handleDownload}
              className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-5 py-3 text-xs font-bold text-slate-950 transition hover:brightness-110 disabled:opacity-60"
            >
              {isDownloading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Downloading...
                </>
              ) : (
                <>
                  <Download className="h-4 w-4" />
                  Download Final MP4
                </>
              )}
            </button>
          </div>

          <div className="bg-black p-3 sm:p-5">
            <video
              src={videoSrc}
              controls
              playsInline
              preload="metadata"
              className={`mx-auto w-full rounded-xl bg-black ${
                result.aspect_ratio === "9:16"
                  ? "aspect-[9/16] max-h-[640px] max-w-sm"
                  : "aspect-video max-h-[560px]"
              }`}
            />
          </div>

          {result.scenes && result.scenes.length > 0 && (
            <div className="border-t border-white/10">
              <button
                type="button"
                onClick={() => setScenesExpanded((prev) => !prev)}
                className="flex w-full items-center justify-between px-5 py-3.5 text-left text-xs font-semibold text-slate-300 transition hover:bg-white/5 hover:text-white"
              >
                <span>Scene-by-Scene Script & Sync Breakdown ({result.scenes.length} scenes)</span>
                {scenesExpanded ? (
                  <ChevronUp className="h-4 w-4" />
                ) : (
                  <ChevronDown className="h-4 w-4" />
                )}
              </button>

              {scenesExpanded && (
                <div className="grid gap-2.5 border-t border-white/10 p-5 sm:grid-cols-2">
                  {result.scenes.map((sc) => (
                    <div
                      key={sc.scene}
                      className="rounded-xl border border-white/10 bg-[#14192a] p-3.5 text-xs"
                    >
                      <div className="mb-1.5 flex items-center justify-between">
                        <span className="font-bold text-violet-300">
                          Scene {sc.scene} ({formatDuration(sc.start_time)})
                        </span>
                        <span className="font-mono text-[11px] text-slate-400">
                          {sc.duration.toFixed(1)}s • {sc.visual_mode_used}
                        </span>
                      </div>
                      <p className="mb-1.5 text-slate-200">{sc.narration}</p>
                      <p className="text-[11px] text-slate-500">Visual: {sc.visual_query}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
