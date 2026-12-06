"use client";

import type { AspectRatio } from "@/types/studio";

interface AspectRatioCardsProps {
  value: AspectRatio;
  onChange: (ratio: AspectRatio) => void;
  disabled?: boolean;
}

export function AspectRatioCards({ value, onChange, disabled = false }: AspectRatioCardsProps) {
  const options: {
    ratio: AspectRatio;
    title: string;
    subtitle: string;
    resolution: string;
  }[] = [
    {
      ratio: "9:16",
      title: "9:16 Reels / Shorts",
      subtitle: "Vertical 1080×1920",
      resolution: "TikTok, YT Shorts, IG Reels",
    },
    {
      ratio: "16:9",
      title: "16:9 YouTube",
      subtitle: "Widescreen 1920×1080",
      resolution: "YouTube & Landscape HD",
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-3">
      {options.map((opt) => {
        const selected = value === opt.ratio;
        return (
          <button
            key={opt.ratio}
            type="button"
            disabled={disabled}
            onClick={() => onChange(opt.ratio)}
            className={`group flex items-center gap-3 rounded-xl border p-3.5 text-left transition ${
              selected
                ? "border-violet-500/80 bg-violet-500/15 shadow-[0_0_24px_-8px_rgba(139,92,246,0.5)]"
                : "border-white/10 bg-[#131726] hover:border-white/20 hover:bg-[#171c2e]"
            } disabled:cursor-not-allowed disabled:opacity-60`}
          >
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-black/30">
              {opt.ratio === "9:16" ? (
                <div
                  className={`h-7 w-4 rounded-sm border-2 transition ${
                    selected ? "border-violet-400 bg-violet-400/20" : "border-slate-500"
                  }`}
                />
              ) : (
                <div
                  className={`h-4 w-7 rounded-sm border-2 transition ${
                    selected ? "border-violet-400 bg-violet-400/20" : "border-slate-500"
                  }`}
                />
              )}
            </div>
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-white">{opt.title}</div>
              <div className="truncate text-xs text-slate-400">{opt.subtitle}</div>
              <div className="truncate text-[11px] text-slate-500">{opt.resolution}</div>
            </div>
          </button>
        );
      })}
    </div>
  );
}
