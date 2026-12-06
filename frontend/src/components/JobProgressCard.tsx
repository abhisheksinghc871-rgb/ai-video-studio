"use client";

import { Loader2 } from "lucide-react";

interface JobProgressCardProps {
  title: string;
  progress: number;
  message: string;
  jobId?: string | null;
}

export function JobProgressCard({ title, progress, message, jobId }: JobProgressCardProps) {
  const clamped = Math.max(0, Math.min(100, Math.round(progress)));

  return (
    <div className="rounded-2xl border border-violet-500/30 bg-gradient-to-br from-violet-950/35 via-[#121628] to-[#0f1320] p-5 shadow-glow">
      <div className="mb-3 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-500/20 text-violet-300">
            <Loader2 className="h-5 w-5 animate-spin" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-white">{title}</h3>
            <p className="text-xs text-slate-300">{message || "Processing..."}</p>
          </div>
        </div>
        <div className="text-right">
          <span className="font-mono text-lg font-bold text-violet-300">{clamped}%</span>
          {jobId && <div className="font-mono text-[10px] text-slate-500">{jobId}</div>}
        </div>
      </div>

      <div className="h-2.5 w-full overflow-hidden rounded-full bg-white/10">
        <div
          className="h-full rounded-full bg-gradient-to-r from-violet-500 via-indigo-400 to-cyan-400 transition-all duration-500 ease-out"
          style={{ width: `${Math.max(4, clamped)}%` }}
        />
      </div>
    </div>
  );
}
