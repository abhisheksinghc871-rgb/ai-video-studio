import type {
  HealthResponse,
  JobResponse,
  PromptVideoJobResult,
  PromptVideoRequest,
  YouTubeClipJobResult,
  YouTubeClipRequest,
  YouTubeInfoResponse,
} from "@/types/studio";

export function normalizeBackendUrl(rawUrl: string): string {
  return rawUrl.trim().replace(/\/+$/, "");
}

export function buildOutputUrl(backendUrl: string, relativePath: string): string {
  const base = normalizeBackendUrl(backendUrl);
  const path = relativePath.startsWith("/") ? relativePath : `/${relativePath}`;
  return `${base}${path}`;
}

export function buildDownloadUrl(backendUrl: string, relativePath: string): string {
  const base = normalizeBackendUrl(backendUrl);
  const trimmed = relativePath.trim().replace(/^\/+/, "");
  const cleanPath = trimmed.startsWith("outputs/") ? trimmed.slice("outputs/".length) : trimmed;
  const encoded = cleanPath
    .split("/")
    .map((segment) => encodeURIComponent(segment))
    .join("/");
  return `${base}/api/download/${encoded}`;
}

export function extractYouTubeVideoId(url: string): string | null {
  const trimmed = url.trim();
  if (!trimmed) return null;

  try {
    const parsed = new URL(trimmed);
    const host = parsed.hostname.replace(/^www\./, "").toLowerCase();

    if (host === "youtu.be") {
      const id = parsed.pathname.split("/").filter(Boolean)[0];
      return id && /^[a-zA-Z0-9_-]{11}$/.test(id) ? id : null;
    }

    if (
      host === "youtube.com" ||
      host === "m.youtube.com" ||
      host === "music.youtube.com"
    ) {
      const vParam = parsed.searchParams.get("v");
      if (vParam && /^[a-zA-Z0-9_-]{11}$/.test(vParam)) {
        return vParam;
      }
      const segments = parsed.pathname.split("/").filter(Boolean);
      if (
        segments.length >= 2 &&
        (segments[0] === "shorts" || segments[0] === "live" || segments[0] === "embed")
      ) {
        return /^[a-zA-Z0-9_-]{11}$/.test(segments[1]) ? segments[1] : null;
      }
    }
  } catch {
    return null;
  }

  return null;
}

export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const rounded = Math.round(seconds);
  const hrs = Math.floor(rounded / 3600);
  const mins = Math.floor((rounded % 3600) / 60);
  const secs = rounded % 60;
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

async function parseErrorMessage(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: string; error?: string; message?: string };
    return data.detail || data.error || data.message || `Request failed (${response.status})`;
  } catch {
    return `Request failed with status ${response.status}`;
  }
}

class HttpStatusError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

class JobExecutionError extends Error {}

async function fetchWithTimeout(
  input: string,
  init: RequestInit,
  timeoutMs: number
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(input, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s.`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function checkBackendHealth(backendUrl: string): Promise<HealthResponse> {
  const base = normalizeBackendUrl(backendUrl);
  if (!base) {
    throw new Error("Backend Server URL is required.");
  }

  const res = await fetchWithTimeout(
    `${base}/health`,
    {
      method: "GET",
      cache: "no-store",
    },
    8000
  );
  if (!res.ok) {
    throw new HttpStatusError(res.status, await parseErrorMessage(res));
  }
  return (await res.json()) as HealthResponse;
}

export async function fetchYouTubeInfo(
  backendUrl: string,
  url: string,
  cookiesTxt?: string
): Promise<YouTubeInfoResponse> {
  const base = normalizeBackendUrl(backendUrl);
  const res = await fetchWithTimeout(
    `${base}/api/youtube/info`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: url.trim(),
        cookies_txt: cookiesTxt?.trim() ? cookiesTxt.trim() : null,
      }),
    },
    25_000
  );
  if (!res.ok) {
    throw new HttpStatusError(res.status, await parseErrorMessage(res));
  }
  return (await res.json()) as YouTubeInfoResponse;
}

export async function startYouTubeClipJob(
  backendUrl: string,
  geminiKey: string,
  payload: YouTubeClipRequest
): Promise<JobResponse<YouTubeClipJobResult>> {
  const base = normalizeBackendUrl(backendUrl);
  const res = await fetchWithTimeout(
    `${base}/api/youtube/clip`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Gemini-Key": geminiKey.trim(),
      },
      body: JSON.stringify(payload),
    },
    30_000
  );
  if (!res.ok) {
    throw new HttpStatusError(res.status, await parseErrorMessage(res));
  }
  return (await res.json()) as JobResponse<YouTubeClipJobResult>;
}

export async function startPromptVideoJob(
  backendUrl: string,
  geminiKey: string,
  payload: PromptVideoRequest
): Promise<JobResponse<PromptVideoJobResult>> {
  const base = normalizeBackendUrl(backendUrl);
  const res = await fetchWithTimeout(
    `${base}/api/video/generate`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Gemini-Key": geminiKey.trim(),
      },
      body: JSON.stringify(payload),
    },
    30_000
  );
  if (!res.ok) {
    throw new HttpStatusError(res.status, await parseErrorMessage(res));
  }
  return (await res.json()) as JobResponse<PromptVideoJobResult>;
}

export async function getJobStatus<TResult>(
  backendUrl: string,
  jobId: string
): Promise<JobResponse<TResult>> {
  const base = normalizeBackendUrl(backendUrl);
  const res = await fetchWithTimeout(
    `${base}/api/jobs/${encodeURIComponent(jobId)}`,
    {
      method: "GET",
      cache: "no-store",
    },
    15_000
  );
  if (!res.ok) {
    throw new HttpStatusError(res.status, await parseErrorMessage(res));
  }
  return (await res.json()) as JobResponse<TResult>;
}

async function waitWithAbort(ms: number, signal?: AbortSignal): Promise<void> {
  await new Promise<void>((resolve, reject) => {
    const timeout = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);

    function onAbort() {
      clearTimeout(timeout);
      reject(new Error("Polling cancelled."));
    }

    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export async function pollJobUntilDone<TResult>(
  backendUrl: string,
  jobId: string,
  onProgress: (job: JobResponse<TResult>) => void,
  signal?: AbortSignal,
  intervalMs = 2000
): Promise<JobResponse<TResult>> {
  let consecutiveTransientErrors = 0;
  const maxTransientErrors = 5;

  while (true) {
    if (signal?.aborted) {
      throw new Error("Polling cancelled.");
    }

    try {
      const job = await getJobStatus<TResult>(backendUrl, jobId);
      consecutiveTransientErrors = 0;
      onProgress(job);

      if (job.status === "completed") {
        return job;
      }
      if (job.status === "failed") {
        throw new JobExecutionError(job.error || job.message || "Job failed on backend.");
      }
    } catch (err) {
      if (err instanceof JobExecutionError) {
        throw err;
      }
      if (err instanceof Error && err.message === "Polling cancelled.") {
        throw err;
      }
      // Fatal client errors (e.g. 404 job expired/missing, 401 invalid key, 400 bad input)
      if (err instanceof HttpStatusError && err.status >= 400 && err.status < 500) {
        throw err;
      }

      consecutiveTransientErrors += 1;
      if (consecutiveTransientErrors > maxTransientErrors) {
        throw err;
      }
      await waitWithAbort(intervalMs * consecutiveTransientErrors, signal);
      continue;
    }

    await waitWithAbort(intervalMs, signal);
  }
}

export function downloadVideoFile(downloadUrl: string, filename: string): void {
  const anchor = document.createElement("a");
  anchor.href = downloadUrl;
  anchor.download = filename || "video.mp4";
  anchor.rel = "noopener noreferrer";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}
