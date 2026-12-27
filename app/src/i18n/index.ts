/** Язык интерфейса. Исходный язык программы — русский; украинский и английский — словари «русская строка → перевод»
 *  (app/src/i18n/{uk,en}.json, список строк собирает app/scripts/i18n_extract.py).
 *
 *  Переводится то, что видно на экране: текст и подсказки (placeholder, title, aria-label), в том числе сообщения
 *  сервера. Свои тексты пользователя (сценарий, названия, поля ввода) не трогаются: поля ввода пропускаются,
 *  а блок можно пометить data-notr. Строка переводится целиком, по шаблону с {0} или по частям через « · »;
 *  незнакомая — остаётся как есть, поэтому чужой текст не превращается в смесь языков. */
import uk from './uk.json';
import en from './en.json';

export type Lang = 'ru' | 'uk' | 'en';
export const LANGS: { id: Lang; label: string }[] = [
  { id: 'ru', label: 'Русский' }, { id: 'uk', label: 'Українська' }, { id: 'en', label: 'English' },
];
const DICTS: Record<Exclude<Lang, 'ru'>, Record<string, string>> = { uk, en };

interface Pattern { re: RegExp; out: string }
let lang: Lang = 'ru';
let dict: Record<string, string> = {};
let patterns: Pattern[] = [];

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
function build(d: Record<string, string>): Pattern[] {
  return Object.entries(d)
    .filter(([k]) => /\{\d+\}/.test(k) && (k.replace(/\{\d+\}/g, '').match(/[А-Яа-яЁё]/g) ?? []).length >= 2)  // «{0} {1}» шаблоном не считается
    .sort((a, b) => b[0].length - a[0].length)  // длинные шаблоны точнее — первыми
    .map(([k, v]) => ({ re: new RegExp('^' + esc(k).replace(/\\\{\d+\\\}/g, '([\\s\\S]+?)') + '$'), out: v }));
}

function one(s: string, depth = 0): string | null {
  if (s in dict) return dict[s];
  const core = s.trim();
  if (core !== s && core in dict) return s.slice(0, s.indexOf(core)) + dict[core] + s.slice(s.indexOf(core) + core.length);
  if (depth > 1) return null;
  for (const p of patterns) {
    const m = s.match(p.re);
    if (m) {  // в исходной строке {0}, {1}… идут по порядку — группа n+1 это {n}; перевод ставит их где нужно
      return p.out.replace(/\{(\d+)\}/g, (_, n) => {
        const v = m[+n + 1] ?? '';
        return one(v, depth + 1) ?? v;
      });
    }
  }
  return null;
}

/** Перевод строки на текущий язык; незнакомая строка возвращается как есть. */
export function tr(s: string): string {
  if (lang === 'ru' || !s || !/[А-Яа-яЁё]/.test(s)) return s;
  const r = one(s);
  if (r !== null) return r;
  const num = s.match(/^(\s*(?:[·≈]\s*)?)(\d[\d\s\u00a0.,]*)\s+([А-Яа-яЁё.]+)(\s*)$/);  // «· 2 части», «1 272 слов», «5,7 ГБ»
  const w = num && (dict[num[3]] ?? dict[' ' + num[3]]?.trim());
  if (num && w) return num[1] + num[2] + ' ' + w + num[4];
  if (s.includes(' · ')) {  // «Монтаж · 14.12, 18:24» — каждая часть отдельно, незнакомые остаются
    const parts = s.split(' · ');
    const out = parts.map((p) => one(p) ?? p);
    if (out.some((p, i) => p !== parts[i])) return out.join(' · ');
  }
  return s;
}

// ---- экран: исходный (русский) текст узлов хранится рядом, чтобы переключение языка шло от оригинала
const orig = new WeakMap<Node, string>();
const shown = new WeakMap<Node, string>();
const ATTRS = ['placeholder', 'title', 'aria-label'];
const attrOrig = new WeakMap<Element, Record<string, string>>();
const attrShown = new WeakMap<Element, Record<string, string>>();
const SKIP = 'textarea, input, [contenteditable="true"], script, style, [data-notr]';

function textNode(n: Text) {
  const p = n.parentElement;
  if (!p || p.closest(SKIP)) return;
  const v = n.nodeValue ?? '';
  if (shown.get(n) !== v) orig.set(n, v);  // текст поменял React — это новый оригинал
  const o = orig.get(n) ?? v;
  const t = tr(o);
  if (t !== v) n.nodeValue = t;
  shown.set(n, t);
}

function attrs(el: Element) {
  if (el.closest('[data-notr]')) return;
  const o = attrOrig.get(el) ?? {};
  const s = attrShown.get(el) ?? {};
  for (const a of ATTRS) {
    const v = el.getAttribute(a);
    if (v === null) continue;
    if (s[a] !== v) o[a] = v;
    const t = tr(o[a]);
    if (t !== v) el.setAttribute(a, t);
    s[a] = t;
  }
  attrOrig.set(el, o);
  attrShown.set(el, s);
}

function walk(root: Node) {
  if (root.nodeType === Node.TEXT_NODE) return textNode(root as Text);
  if (root.nodeType !== Node.ELEMENT_NODE) return;
  const el = root as Element;
  attrs(el);
  const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    if (n.nodeType === Node.TEXT_NODE) textNode(n as Text);
    else attrs(n as Element);
  }
}

let observer: MutationObserver | null = null;
let titleOrig = '';

export function setLang(next: Lang) {
  lang = next;
  dict = next === 'ru' ? {} : DICTS[next];
  patterns = next === 'ru' ? [] : build(dict);
  document.documentElement.lang = next;
  if (!titleOrig) titleOrig = document.title;
  document.title = tr(titleOrig);
  walk(document.body);
  if (!observer) {
    observer = new MutationObserver((ms) => {
      for (const m of ms) {
        if (m.type === 'characterData') textNode(m.target as Text);
        else if (m.type === 'attributes') attrs(m.target as Element);
        else m.addedNodes.forEach(walk);
      }
    });
    observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }
}

export const getLang = () => lang;

/** Для разработки: русские строки на экране, у которых нет перевода (в консоли: window.__untranslated()). */
export function untranslated(): string[] {
  const out = new Set<string>();
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    const p = (n as Text).parentElement;
    const o = orig.get(n) ?? n.nodeValue ?? '';
    if (p && !p.closest(SKIP) && /[А-Яа-яЁё]/.test(o) && tr(o) === o) out.add(o.trim());
  }
  return [...out];
}
(window as unknown as { __untranslated: typeof untranslated }).__untranslated = untranslated;
