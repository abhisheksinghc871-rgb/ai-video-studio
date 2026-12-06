"use client";

import { useState } from "react";
import {
  CheckCircle2,
  Eye,
  EyeOff,
  Film,
  KeyRound,
  RefreshCw,
  Server,
  Sparkles,
} from "lucide-react";
import type { ConnectionStatus, HealthResponse } from "@/types/studio";

interface StudioHeaderProps {
  backendUrl: string;
  onBackendUrlChange: (value: string) => void;
  geminiKey: string;
  onGeminiKeyChange: (value: string) => void;
  connectionStatus: ConnectionStatus;
  healthInfo: HealthResponse | null;
  connectionError: string | null;
  onRecheckConnection: () => void;
}

export function StudioHeader({
  backendUrl,
  onBackendUrlChange,
  geminiKey,
  onGeminiKeyChange,
  connectionStatus,
  healthInfo,
  connectionError,
  onRecheckConnection,
}: StudioHeaderProps) {
  const [showKey, setShowKey] = useState(false);

  const isConnected = connectionStatus === "connected";
  const isChecking = connectionStatus === "checking";

  return (
    <header className="sticky top-0 z-30 border-b border-white/10 bg-[#07090f]/85 backdrop-blur-xl">
      <div className="mx-auto max-w-7xl px-4 py-4 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          {/* Brand */}
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 via-indigo-500 to-cyan-400 shadow-glow">
                <Film className="h-5 w-5 text-white" />
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <h1 className="text-base font-bold tracking-tight text-white sm:text-lg">
                    AI Video Studio
                  </h1>
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                    <Sparkles className="h-3 w-3" />
                    Zero Watermark
                  </span>
                </div>
                <p className="text-xs text-slate-400">
                  Powered by Gemini 2.5 Flash • Single API Key • Colab GPU Ready
                </p>
              </div>
            </div>

            {/* Mobile Connection Status */}
            <div className="lg:hidden">
              <StatusBadge
                connectionStatus={connectionStatus}
                healthInfo={healthInfo}
                connectionError={connectionError}
                onRecheck={onRecheckConnection}
                isConnected={isConnected}
                isChecking={isChecking}
              />
            </div>
          </div>

          {/* API Settings Bar + Desktop Connection Status */}
          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center lg:flex-1 lg:justify-end">
            {/* Backend URL Input */}
            <div className="relative flex-1 lg:max-w-xs">
              <label htmlFor="backend-url-input" className="sr-only">
                Backend Server URL
              </label>
              <Server className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                id="backend-url-input"
                type="url"
                value={backendUrl}
                onChange={(e) => onBackendUrlChange(e.target.value)}
                placeholder="https://xxxx.trycloudflare.com"
                spellCheck={false}
                className="w-full rounded-xl border border-white/10 bg-[#111524] py-2 pl-9 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-violet-500/70 focus:outline-none focus:ring-2 focus:ring-violet-500/20"
              />
            </div>

            {/* Gemini API Key Input */}
            <div className="relative flex-1 lg:max-w-xs">
              <label htmlFor="gemini-key-input" className="sr-only">
                Gemini API Key
              </label>
              <KeyRound className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                id="gemini-key-input"
                type={showKey ? "text" : "password"}
                value={geminiKey}
                onChange={(e) => onGeminiKeyChange(e.target.value)}
                placeholder="Paste Gemini API Key (AIza...)"
                spellCheck={false}
                autoComplete="off"
                className="w-full rounded-xl border border-white/10 bg-[#111524] py-2 pl-9 pr-14 text-xs text-slate-100 placeholder:text-slate-500 focus:border-violet-500/70 focus:outline-none focus:ring-2 focus:ring-violet-500/20"
              />
              <div className="absolute right-2 top-1/2 flex -translate-y-1/2 items-center gap-1">
                {geminiKey.trim().length > 0 && (
                  <CheckCircle2
                    className="h-3.5 w-3.5 text-emerald-400"
                    aria-label="Key saved locally"
                  />
                )}
                <button
                  type="button"
                  onClick={() => setShowKey((prev) => !prev)}
                  className="rounded-md p-1 text-slate-400 transition hover:bg-white/10 hover:text-white"
                  aria-label={showKey ? "Hide Gemini API Key" : "Show Gemini API Key"}
                >
                  {showKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>

            {/* Desktop Connection Status */}
            <div className="hidden lg:block">
              <StatusBadge
                connectionStatus={connectionStatus}
                healthInfo={healthInfo}
                connectionError={connectionError}
                onRecheck={onRecheckConnection}
                isConnected={isConnected}
                isChecking={isChecking}
              />
            </div>
          </div>
        </div>
      </div>
    </header>
  );
}

interface StatusBadgeProps {
  connectionStatus: ConnectionStatus;
  healthInfo: HealthResponse | null;
  connectionError: string | null;
  onRecheck: () => void;
  isConnected: boolean;
  isChecking: boolean;
}

function StatusBadge({
  connectionStatus,
  healthInfo,
  connectionError,
  onRecheck,
  isConnected,
  isChecking,
}: StatusBadgeProps) {
  const titleText = isConnected
    ? `FFmpeg: ${healthInfo?.binaries.ffmpeg ? "OK" : "Missing"} | Active jobs: ${healthInfo?.active_jobs ?? 0}`
    : connectionError || "Enter your Colab Cloudflare URL to connect";

  const pillClasses = isConnected
    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
    : isChecking
      ? "border-amber-500/30 bg-amber-500/10 text-amber-300"
      : "border-rose-500/30 bg-rose-500/10 text-rose-300";

  const dotClasses = isConnected
    ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.9)]"
    : isChecking
      ? "bg-amber-400 animate-pulse"
      : "bg-rose-500 shadow-[0_0_8px_rgba(244,63,94,0.8)]";

  const label =
    connectionStatus === "connected"
      ? "Engine Connected"
      : connectionStatus === "checking"
        ? "Checking..."
        : "Disconnected";

  return (
    <div
      title={titleText}
      className={`inline-flex items-center gap-2 rounded-xl border px-3 py-2 text-xs font-medium transition ${pillClasses}`}
    >
      <span className={`h-2 w-2 rounded-full ${dotClasses}`} />
      <span className="whitespace-nowrap">{label}</span>
      <button
        type="button"
        onClick={onRecheck}
        disabled={isChecking}
        title="Ping /health endpoint"
        className="rounded p-0.5 opacity-80 transition hover:bg-white/10 hover:opacity-100 disabled:opacity-40"
        aria-label="Recheck backend health"
      >
        <RefreshCw className={`h-3.5 w-3.5 ${isChecking ? "animate-spin" : ""}`} />
      </button>
    </div>
  );
}
