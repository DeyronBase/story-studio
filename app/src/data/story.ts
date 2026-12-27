// Тип истории — как его отдаёт сервер (GET /api/stories).

export type StoryStatus = 'new' | 'shortlist' | 'in_production' | 'produced' | 'rejected';

export interface StoryPart {
  url?: string | null;
  deleted?: boolean;
  kind: 'original' | 'update' | 'op_comment';
  title: string;
  date: string;
  words: number;
  minutes?: number; // сколько минут ролика даёт история без растягивания
  excerpt: string;
}

export interface Story {
  id: string;
  title: string;      // русский заголовок, если история размечена; иначе оригинальный
  titleEn?: string;   // оригинальный заголовок с Reddit
  quickScore?: boolean; // оценка быстрая (Haiku), а не глубокая (Opus)
  subreddit: string;
  author: string;
  category: string;
  summary: string;
  words: number;
  minutes: number; // сколько минут ролика даёт история без растягивания (считает сервер)
  updates: number;
  date: string;
  upvotes: number;
  comments: number;
  score: number; // AI-рейтинг 0–100, 0 — ещё не оценена
  scores: { conflict: number; emotion: number; intrigue: number; twists: number; resolution: number; length: number; visual: number } | null;
  status: StoryStatus;
  rejectReason?: string;
  favorite: boolean;
  url: string;
  hasResolution: boolean;
  parts: StoryPart[];
  directionId?: string | null;
  deleted?: boolean;
  projectId?: string | null;
  source?: string;
}

