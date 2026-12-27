export type ProjectStatus = 'review' | 'running' | 'waiting' | 'failed' | 'done';
export interface Project {
  id: string; title: string; storyId: string; hue: number; status: ProjectStatus;
  step: number; // 0..4 — Сценарий, Персонажи, Сцены, Озвучка, Видео; 5 = готово
  note: string; updated: string; duration?: string | null;
  updatedAt?: number; scriptWords?: number | null; jobId?: number | null; cover?: string | null;
  settings?: { voice: string; style: string; avatar: string; length: '12' | '20' | '40' | '60' };
  /** этапы по фактам (файлы и очередь): они идут параллельно, поэтому у каждого своё состояние */
  stages?: { id: 'script' | 'voice' | 'cast' | 'scenes' | 'video'; state: 'done' | 'run' | 'queue' | 'error' | 'todo'; text: string }[] | null;
}

/** «10 мин назад» из отметки времени сервера */
export function ago(ts: number): string {
  const m = Math.max(0, Math.round((Date.now() / 1000 - ts) / 60));
  if (m < 1) return 'сейчас';
  if (m < 60) return `${m} мин назад`;
  if (m < 1440) return `${Math.round(m / 60)} ч назад`;
  const d = Math.round(m / 1440);
  return d === 1 ? 'вчера' : `${d} дн назад`;
}

/** Проект сейчас занят: идёт работа или стоит в очереди */
export const isBusy = (p?: Project) => p?.status === 'running' || (p?.status === 'waiting' && p.note === 'В очереди');

export const fromServer = (p: Omit<Project, 'updated'> & { updatedAt: number }): Project => ({ ...p, updated: ago(p.updatedAt) });

export const projectSteps = ['Сценарий', 'Озвучка', 'Персонажи', 'Сцены', 'Видео'];
const STAGE_IDS = ['script', 'voice', 'cast', 'scenes', 'video'] as const;
const OLD = [0, 3, 1, 2, 4]; // где этот этап стоял в старом поле «шаг»

/** Мини-полоска этапа на карточках: d — готово, r — идёт, f — ошибка, w — ждёт проверки; по этапам от сервера */
export function stageMark(p: Project, i: number): string {
  const g = p.stages?.find((x) => x.id === STAGE_IDS[i]);
  if (g) return g.state === 'done' ? 'd' : g.state === 'run' ? 'r' : g.state === 'error' ? 'f' : '';
  const k = OLD[i];
  return k < p.step ? 'd' : k === p.step ? ({ running: 'r', review: 'w', failed: 'f' } as Record<string, string>)[p.status] ?? '' : '';
}

export const projectStatus: Record<ProjectStatus, [string, string]> = {
  review: ['Ждёт проверки', 'amber'], running: ['В работе', 'violet'], waiting: ['В очереди', ''], failed: ['Ошибка', 'red'], done: ['Готово', 'green'],
};
