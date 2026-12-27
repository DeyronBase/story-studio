import { isTauri } from '@tauri-apps/api/core';

/** Открыть ссылку в обычном браузере (в окне программы — через системный обработчик). */
export async function openUrl(url: string) {
  if (!/^https:\/\/(www\.)?reddit\.com\//.test(url)) return;
  if (isTauri()) {
    const { openUrl: open } = await import('@tauri-apps/plugin-opener');
    await open(url);
  } else window.open(url, '_blank', 'noopener');
}
