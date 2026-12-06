export type AspectRatio = "9:16" | "16:9";
export type VisualMode = "real_ai_video" | "ai_images" | "stock_video";
export type ConnectionStatus = "idle" | "checking" | "connected" | "disconnected";
export type JobStatus = "queued" | "processing" | "completed" | "failed";

export interface HealthResponse {
  status: string;
  binaries: {
    ffmpeg: boolean;
    ffprobe: boolean;
  };
  outputs_dir: string;
  active_jobs: number;
  cleanup_max_age_seconds: number;
}

export interface YouTubeInfoResponse {
  id: string | null;
  title: string;
  duration: number;
  channel: string;
  thumbnail: string | null;
  webpage_url: string;
  available_subtitles: string[];
}

export interface YouTubeClipRequest {
  url: string;
  num_clips: number;
  clip_duration: number;
  aspect_ratio: AspectRatio;
  cookies_txt?: string | null;
}

export interface ViralClipResult {
  index: number;
  title: string;
  reason: string;
  viral_score: number;
  start_time: number;
  end_time: number;
  duration: number;
  aspect_ratio: AspectRatio;
  filename: string;
  url: string;
}

export interface YouTubeClipJobResult {
  job_id: string;
  source_title: string;
  source_duration: number;
  aspect_ratio: AspectRatio;
  clips: ViralClipResult[];
}

export interface PromptVideoRequest {
  prompt: string;
  duration_seconds: number;
  aspect_ratio: AspectRatio;
  voice: string;
  visual_mode: VisualMode;
  include_voiceover: boolean;
}

export interface PromptVideoScene {
  scene: number;
  start_time: number;
  duration: number;
  narration: string;
  visual_query: string;
  visual_mode_used: string;
}

export interface PromptVideoJobResult {
  job_id: string;
  title: string;
  aspect_ratio: AspectRatio;
  voice: string;
  visual_mode: VisualMode;
  model_used?: string;
  include_voiceover?: boolean;
  duration: number;
  scene_count: number;
  filename: string;
  url: string;
  scenes: PromptVideoScene[];
}

export interface JobResponse<TResult = YouTubeClipJobResult | PromptVideoJobResult> {
  job_id: string;
  job_type: "youtube_clip" | "prompt_video";
  status: JobStatus;
  progress: number;
  message: string;
  created_at: number;
  updated_at: number;
  result: TResult | null;
  error: string | null;
}

export interface VoicePreset {
  id: string;
  label: string;
  language: string;
  badge: string;
}
