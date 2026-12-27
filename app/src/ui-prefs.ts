/** Язык и тема интерфейса: применяются до первого кадра (копия в localStorage), источник — настройки сервера. */
import { setLang, type Lang } from './i18n';

export type Theme = 'dark' | 'light';
const KEY = 'storystudio.ui';

export function applyUi(lang: Lang, theme: Theme) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
  setLang(lang);
  try { localStorage.setItem(KEY, JSON.stringify({ lang, theme })); } catch { /* приватный режим — не страшно */ }
}

/** При запуске: последнее выбранное (без мигания), затем — что сохранено на сервере. */
export function bootUi() {
  let saved: { lang?: Lang; theme?: Theme } = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch { /* пусто */ }
  applyUi(saved.lang ?? 'ru', saved.theme ?? 'dark');
}
