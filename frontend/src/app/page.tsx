"use client";

import { useCallback, useEffect, useState } from "react";
import { Scissors, Sparkles, Wand2 } from "lucide-react";
import { PromptVideoTab } from "@/components/PromptVideoTab";
import { StudioHeader } from "@/components/StudioHeader";
import { YouTubeClipperTab } from "@/components/YouTubeClipperTab";
import { checkBackendHealth, normalizeBackendUrl } from "@/lib/api";
import type { ConnectionStatus, HealthResponse } from "@/types/studio";

type StudioMode = "youtube_clipper" | "prompt_video";

const STORAGE_KEYS = {
  backendUrl: "ai_video_studio_backend_url",
  geminiKey: "ai_video_studio_gemini_key",
} as const;

export default function StudioHomePage() {
  const [activeMode, setActiveMode] = useState<StudioMode>("youtube_clipper");
  const [backendUrl, setBackendUrl] = useState("");
  const [geminiKey, setGeminiKey] = useState("");
  const [hydrated, setHydrated] = useState(false);

  const [connectionStatus, setConnectionStatus] = useState<ConnectionStatus>("disconnected");
  const [healthInfo, setHealthInfo] = useState<HealthResponse | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);

  // Hydrate settings from localStorage on client mount
  useEffect(() => {
    try {
      const savedUrl = window.localStorage.getItem(STORAGE_KEYS.backendUrl) || "";
      const savedKey = window.localStorage.getItem(STORAGE_KEYS.geminiKey) || "";
      setBackendUrl(savedUrl);
      setGeminiKey(savedKey);
    } catch {
      // Ignore storage restrictions
    } finally {
      setHydrated(true);
    }
  }, []);

  const handleBackendUrlChange = useCallback((value: string) => {
    setBackendUrl(value);
    try {
      window.localStorage.setItem(STORAGE_KEYS.backendUrl, value);
    } catch {
      // Ignore storage errors
    }
  }, []);

  const handleGeminiKeyChange = useCallback((value: string) => {
    setGeminiKey(value);
    try {
      window.localStorage.setItem(STORAGE_KEYS.geminiKey, value);
    } catch {
      // Ignore storage errors
    }
  }, []);

  const verifyHealth = useCallback(async (urlToCheck: string) => {
    const normalized = normalizeBackendUrl(urlToCheck);
    if (!normalized) {
      setConnectionStatus("disconnected");
      setHealthInfo(null);
      setConnectionError("Enter your Colab Cloudflare URL to connect.");
      return;
    }

    setConnectionStatus("checking");
    setConnectionError(null);

    try {
      const info = await checkBackendHealth(normalized);
      setHealthInfo(info);
      setConnectionStatus("connected");
      setConnectionError(null);
    } catch (err) {
      setHealthInfo(null);
      setConnectionStatus("disconnected");
      setConnectionError(err instanceof Error ? err.message : "Backend unreachable.");
    }
  }, []);

  // Debounced automatic health check when backendUrl changes
  useEffect(() => {
    if (!hydrated) return;
    const normalized = normalizeBackendUrl(backendUrl);
    if (!normalized) {
      setConnectionStatus("disconnected");
      setHealthInfo(null);
      setConnectionError("Enter your Colab Cloudflare URL to connect.");
      return;
    }

    const timer = setTimeout(() => {
      void verifyHealth(normalized);
    }, 450);

    return () => clearTimeout(timer);
  }, [backendUrl, hydrated, verifyHealth]);

  // Periodic health refresh every 30s when URL is configured
  useEffect(() => {
    if (!hydrated || !normalizeBackendUrl(backendUrl)) return;
    const interval = setInterval(() => {
      void verifyHealth(backendUrl);
    }, 30_000);
    return () => clearInterval(interval);
  }, [backendUrl, hydrated, verifyHealth]);

  return (
    <div className="relative min-h-screen overflow-x-hidden bg-[#07090f] text-slate-100">
      {/* Subtle studio ambient glow */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-x-0 top-0 h-[420px] bg-[radial-gradient(ellipse_at_top,rgba(124,58,237,0.18),rgba(6,182,212,0.06)_45%,transparent_75%)]"
      />

      <StudioHeader
        backendUrl={backendUrl}
        onBackendUrlChange={handleBackendUrlChange}
        geminiKey={geminiKey}
        onGeminiKeyChange={handleGeminiKeyChange}
        connectionStatus={connectionStatus}
        healthInfo={healthInfo}
        connectionError={connectionError}
        onRecheckConnection={() => void verifyHealth(backendUrl)}
      />

      <main className="relative mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        {/* Studio Mode Switcher */}
        <div className="mb-8 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div
            role="tablist"
            aria-label="Video Studio Modes"
            className="inline-grid grid-cols-2 gap-1.5 rounded-2xl border border-white/10 bg-[#0f1320] p-1.5"
          >
            <button
              role="tab"
              aria-selected={activeMode === "youtube_clipper"}
              type="button"
              onClick={() => setActiveMode("youtube_clipper")}
              className={`flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition sm:text-sm ${
                activeMode === "youtube_clipper"
                  ? "bg-gradient-to-r from-violet-600 to-indigo-600 text-white shadow-md"
                  : "text-slate-400 hover:bg-white/5 hover:text-white"
              }`}
            >
              <Scissors className="h-4 w-4" />
              <span>YouTube Viral Clipper</span>
            </button>

            <button
              role="tab"
              aria-selected={activeMode === "prompt_video"}
              type="button"
              onClick={() => setActiveMode("prompt_video")}
              className={`flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition sm:text-sm ${
                activeMode === "prompt_video"
                  ? "bg-gradient-to-r from-violet-600 to-indigo-600 text-white shadow-md"
                  : "text-slate-400 hover:bg-white/5 hover:text-white"
              }`}
            >
              <Wand2 className="h-4 w-4" />
              <span>Prompt to Video</span>
            </button>
          </div>

          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Sparkles className="h-3.5 w-3.5 text-violet-400" />
            <span>
              {activeMode === "youtube_clipper"
                ? "Auto-detects top viral moments with Gemini 2.5 Flash & burns bold captions"
                : "Generates 0.5–10 min narrated videos with AI art or stock clips & subtitles"}
            </span>
          </div>
        </div>

        {/* Keep both tabs mounted so switching modes preserves inputs & active jobs */}
        <div className={activeMode === "youtube_clipper" ? "block" : "hidden"}>
          <YouTubeClipperTab
            backendUrl={backendUrl}
            geminiKey={geminiKey}
            connectionStatus={connectionStatus}
          />
        </div>

        <div className={activeMode === "prompt_video" ? "block" : "hidden"}>
          <PromptVideoTab
            backendUrl={backendUrl}
            geminiKey={geminiKey}
            connectionStatus={connectionStatus}
          />
        </div>
      </main>
    </div>
  );
}
