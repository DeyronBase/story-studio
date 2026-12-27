// Связь окна с сервером. Адрес и токен выдаёт оболочка Tauri; в браузере (разработка) — из .env.
import { invoke, isTauri } from '@tauri-apps/api/core';

type Info = { url: string; token: string };
let info: Promise<Info> | null = null;
let everOk = false;

let resolved: Info | null = null;

/** Адрес файла проекта/ведущего для <img>/<video> (токен в параметре: заголовок туда не передать). */
/** w — ширина уменьшенной копии картинки (для лент и списков), без w — файл как есть */
export function fileUrl(rel: string | null | undefined, w?: number): string | undefined {
  if (!rel || !resolved) return undefined;
  return `${resolved.url}/api/files/${rel.split('/').map(encodeURIComponent).join('/')}?t=${encodeURIComponent(resolved.token)}${w ? `&thumb=${w}` : ''}`;
}

function backend(): Promise<Info> {
  if (!info) {
    info = isTauri()
      ? invoke<Info>('backend_info')
      : Promise.resolve({
          url: import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8765',
          token: import.meta.env.VITE_API_TOKEN ?? 'dev-token-0123456789',
        });
    info.then((i) => { resolved = i; });
  }
  return info;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { url, token } = await backend();
  const headers: Record<string, string> = { 'X-Studio-Token': token };
  let body = init.body;
  if (init.json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(init.json); }
  let r: Response | null = null;
  const t0 = Date.now();
  while (!r) {
    try {
      r = await fetch(url + path, { ...init, body, headers: { ...headers, ...(init.headers as Record<string, string>) } });
      everOk = true;
    } catch {
      // сразу после запуска окна сервер ещё поднимается — ждём до минуты, потом честная ошибка
      if (everOk || Date.now() - t0 > 60000) throw new ApiError(0, 'Сервер программы не отвечает');
      await new Promise((res) => setTimeout(res, 400));
    }
  }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : msg; } catch { /* не JSON */ }
    throw new ApiError(r.status, msg);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}
