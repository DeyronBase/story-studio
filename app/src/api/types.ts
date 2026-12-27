// Типы ответов сервера (совпадают с backend/src/storystudio)

export interface Direction {
  id: string; name: string; color: string; enabled: boolean;
  subreddits: string[]; keywords: string[]; exclude: string[];
  minWords: number; minUpvotes: number; requireUpdates: boolean; found: number;
}

export interface Connection { id: string; name: string; status: 'ok' | 'warn' | 'off'; detail: string; action: 'check' | 'install' | 'keys' | 'accounts' }

export interface Settings {
  agent: 'claude' | 'codex'; agent_model: string;
  fast_engine: 'agent' | 'api'; api_reserve: boolean; ai_score_top: number; localize: boolean; channel_name: string; voice_template: string; setup_dismissed: boolean; channel_language: string; ui_language?: 'ru' | 'uk' | 'en'; ui_theme?: 'dark' | 'light'; voice_defaults?: Record<string, string>; voice_favorites?: string[]; export_dir?: string;
  cheap_ai_base_url: string; cheap_ai_model: string; flow_url: string;
  video_format: string; video_length: string; review_script: boolean; review_export: boolean; render_device?: string; render_threads?: number;
  keep_awake: boolean; check_deleted: boolean; require_rights: boolean;
  flow_home: string; flow_mode: 'all' | 'one'; flow_inflight: number; flow_pause: string;
  flow_switch_empty: boolean; flow_show_chrome: boolean; flow_credit_limit: string;
  flow_image_model: string; upscale_images?: boolean; upscale_model?: string; flow_video_model: string; flow_video_res: '360p' | '720p' | '1080p'; flow_video_seconds: number; flow_aspect: '16:9' | '9:16'; flow_clip_credits: number;
}

export interface FlowAccount { n: number; on: boolean; credits: number | null; checkedAt: number | null; check: string | null; proxy: boolean; exhaustedUntil: number; running?: boolean; plan?: string | null; can1080?: boolean | null; creditsReset?: string | null }

export interface Style { id: string; name: string; desc: string; prompt: string; custom: boolean; image: string | null }
export interface Host { id: string; name: string; desc: string; status: 'drawing' | 'choose' | 'ready'; note: string; variants: string[]; portrait: string | null; reading: string | null; greeting: string | null; loop: string | null; farewell: string | null; stale: string[]; gen: { image: string; video: string; res: string }; readingMatch: number | null }
