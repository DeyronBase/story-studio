import { useEffect, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { Play, X } from 'lucide-react';

export function Panel({ title, meta, right, children, footer, className = '', flush, style }: {
  title?: ReactNode; meta?: ReactNode; right?: ReactNode; children?: ReactNode; footer?: ReactNode; className?: string; flush?: boolean; style?: CSSProperties;
}) {
  return (
    <section className={`panel ${className}`} style={style}>
      {(title || right) && (
        <div className="panel-h">
          {title && <h3>{title}</h3>}
          {meta && <span className="meta">{meta}</span>}
          {right && <div className="right">{right}</div>}
        </div>
      )}
      <div className={`panel-b ${flush ? 'flush' : ''}`}>{children}</div>
      {footer && <div className="panel-f">{footer}</div>}
    </section>
  );
}

export function Toggle({ on, onChange, disabled }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return <button className={`toggle ${on ? 'on' : ''}`} disabled={disabled} style={disabled ? { opacity: 0.5 } : undefined} onClick={() => onChange(!on)} aria-pressed={on} />;
}

export function Tag({ children, tone = '', dot }: { children: ReactNode; tone?: string; dot?: boolean }) {
  return <span className={`tag ${tone}`}>{dot && <i />}{children}</span>;
}

export function Bar({ value, tone = '' }: { value: number; tone?: string }) {
  return <div className={`bar ${tone}`}><div style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /></div>;
}

export function Seg<T extends string>({ options, value, onChange }: { options: { id: T; label: ReactNode; disabled?: boolean }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map((o) => <button key={o.id} className={value === o.id ? 'on' : ''} disabled={o.disabled} style={o.disabled ? { opacity: 0.35, cursor: 'not-allowed' } : undefined}
        onClick={() => !o.disabled && onChange(o.id)}>{o.label}</button>)}
    </div>
  );
}

export function scoreTone(v: number) {
  if (v >= 85) return { bg: 'linear-gradient(135deg, rgba(62,224,161,.28), rgba(62,224,161,.08))', fg: 'var(--green)' };
  if (v >= 70) return { bg: 'linear-gradient(135deg, rgba(139,108,255,.32), rgba(139,108,255,.1))', fg: 'var(--accent-text)' };
  if (v >= 50) return { bg: 'linear-gradient(135deg, rgba(255,193,77,.25), rgba(255,193,77,.07))', fg: 'var(--amber)' };
  return { bg: 'rgba(var(--fg),.06)', fg: 'var(--muted)' };
}

export function Score({ v, small }: { v: number; small?: boolean }) {
  const t = scoreTone(v);
  return <div className={`score ${small ? 's' : ''}`} style={{ background: t.bg, color: t.fg }}>{v || '—'}</div>;
}

export function Ring({ value, size = 72, stroke = 6 }: { value: number; size?: number; stroke?: number }) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  return (
    <div style={{ position: 'relative', width: size, height: size, flexShrink: 0 }}>
      <svg width={size} height={size}>
        <defs><linearGradient id="rg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#7c5cff" /><stop offset="1" stopColor="#ff5ca8" /></linearGradient></defs>
        <circle cx={size / 2} cy={size / 2} r={r} stroke="rgba(var(--fg),.08)" strokeWidth={stroke} fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r} stroke="url(#rg)" strokeWidth={stroke} fill="none" strokeLinecap="round"
          strokeDasharray={c} strokeDashoffset={c * (1 - value / 100)} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      </svg>
      <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', fontWeight: 750, fontSize: size / 3.4 }}>{value || '—'}</div>
    </div>
  );
}

export function Portrait({ name, hue, size = 40 }: { name: string; hue: number; size?: number }) {
  const ch = (name.match(/\p{L}/u) ?? ['?'])[0].toUpperCase();
  return (
    <div className="portrait" style={{ width: size, height: size, fontSize: size / 2.4, background: `radial-gradient(circle at 30% 25%, hsl(${hue} 70% 68%), hsl(${hue} 60% 42%) 45%, hsl(${(hue + 40) % 360} 55% 20%))` }}>{ch}</div>
  );
}

/** «Кадр» — заглушка изображения: кинематографичный градиент, силуэты, зерно */
export function Shot({ hue, h, ratio, children, style, dim }: { hue: number; h?: number | string; ratio?: string; children?: ReactNode; style?: CSSProperties; dim?: boolean }) {
  const h2 = (hue + 35) % 360;
  return (
    <div className="shot" style={{
      height: h, aspectRatio: ratio, filter: dim ? 'grayscale(.85) brightness(.55)' : undefined,
      background: `radial-gradient(90% 70% at ${20 + (hue % 50)}% 25%, hsl(${hue} 70% 62% / .75), transparent 60%), radial-gradient(80% 80% at 85% 90%, hsl(${h2} 60% 35% / .8), transparent 60%), linear-gradient(160deg, hsl(${hue} 35% 18%), hsl(${h2} 40% 8%))`,
      ...style,
    }}>
      <svg viewBox="0 0 200 112" preserveAspectRatio="none" style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', opacity: 0.5 }}>
        <path d={`M0 ${78 + (hue % 9)} C 40 ${60 + (hue % 14)}, 80 ${84 - (hue % 12)}, 120 ${70 + (hue % 8)} S 180 ${66 + (hue % 10)}, 200 74 V112 H0Z`} fill="rgba(0,0,0,.55)" />
        <ellipse cx={60 + (hue % 90)} cy={46 + (hue % 18)} rx={12 + (hue % 6)} ry={24 + (hue % 6)} fill="rgba(0,0,0,.35)" />
      </svg>
      <div className="grain" />
      {children}
    </div>
  );
}

let toastSet: ((s: string | null) => void) | null = null;
export const toast = (m: string) => toastSet?.(m);
export function ToastHost() {
  const [m, setM] = useState<string | null>(null);
  useEffect(() => { toastSet = setM; return () => { toastSet = null; }; }, []);
  useEffect(() => { if (!m) return; const t = setTimeout(() => setM(null), 2400); return () => clearTimeout(t); }, [m]);
  return m ? <div className="toast"><span className="live" />{m}</div> : null;
}

/** Esc закрывает только верхнее окно: окна встают в стопку по мере открытия. */
const escStack: RefObject<(e: KeyboardEvent) => void>[] = [];
export function useEscape(onEsc: (e: KeyboardEvent) => void, on = true) {
  const ref = useRef(onEsc);
  ref.current = onEsc;
  useEffect(() => {
    if (!on) return;
    escStack.push(ref);
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape' && escStack[escStack.length - 1] === ref) ref.current(e); };
    addEventListener('keydown', k);
    return () => { removeEventListener('keydown', k); escStack.splice(escStack.indexOf(ref), 1); };
  }, [on]);
}

/** Окно программы: шапка с иконкой, заголовок, крестик; Esc и щелчок мимо закрывают. */
export function Modal({ icon, glow, title, extra, onClose, width, style, footer, children }: {
  icon?: ReactNode; glow?: boolean; title: ReactNode; extra?: ReactNode; onClose: () => void; width: number; style?: CSSProperties; footer?: ReactNode; children: ReactNode;
}) {
  useEscape(onClose);
  return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ width: `min(${width}px, 100%)`, height: 'auto', ...style }}>
        <div className="modal-h">
          {icon && <div style={{ width: 40, height: 40, borderRadius: 12, background: 'var(--grad)', display: 'grid', placeItems: 'center', boxShadow: glow ? '0 8px 24px -8px rgba(170,92,255,.8)' : undefined }}>{icon}</div>}
          <h2 className="grow">{title}</h2>
          {extra}
          <button className="btn ghost icon" onClick={onClose}><X size={18} /></button>
        </div>
        {children}
        {footer && <div className="modal-f">{footer}</div>}
      </div>
    </div>
  );
}

/** Вопрос «Да / Отмена» в стиле программы (вместо системного confirm). */
type Ask = { text: string; ok?: string; danger?: boolean; resolve: (v: boolean) => void };
let askSet: ((a: Ask) => void) | null = null;
export const ask = (text: string, o: { ok?: string; danger?: boolean } = {}) =>
  new Promise<boolean>((resolve) => (askSet ? askSet({ text, ...o, resolve }) : resolve(false)));
export function AskHost() {
  const [a, setA] = useState<Ask | null>(null);
  useEffect(() => { askSet = (x) => setA((cur) => { cur?.resolve(false); return x; }); return () => { askSet = null; }; }, []);
  const done = (v: boolean) => { a?.resolve(v); setA(null); };
  useEscape(() => done(false), !!a);
  if (!a) return null;
  return (
    <div className="modal-bg" style={{ zIndex: 60 }} onMouseDown={(e) => e.target === e.currentTarget && done(false)}>
      <div className="modal" style={{ width: 'min(480px, 100%)', height: 'auto' }}>
        <div className="b" style={{ padding: '24px 24px 20px', fontSize: 15, lineHeight: 1.5 }}>{a.text}</div>
        <div className="modal-f">
          <span className="grow" />
          <button className="btn" onClick={() => done(false)}>Отмена</button>
          <button className="btn primary" autoFocus style={a.danger ? { background: 'var(--red)', boxShadow: 'none' } : undefined} onClick={() => done(true)}>{a.ok ?? 'Да'}</button>
        </div>
      </div>
    </div>
  );
}

export const fmt = (n: number) => n.toLocaleString('ru-RU');
/** 8:18 — секунды округляются до целых сразу, чтобы не было «1:60» */
export const dur = (s: number) => { const t = Math.max(0, Math.round(s)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
/** Сколько длилось: «40 с», «12 мин», «1 ч 5 мин» */
export const elapsed = (s: number) => {
  const t = Math.max(0, Math.round(s));
  if (t < 60) return `${t} с`;
  const m = Math.round(t / 60);
  return m < 60 ? `${m} мин` : `${Math.floor(m / 60)} ч ${m % 60} мин`;
};
/** 1 проект, 2 проекта, 5 проектов */
export const plural = (n: number, one: string, few: string, many: string) => {
  const a = Math.abs(n) % 100, b = a % 10;
  return a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many;
};
/** Оттенок-заглушка по имени (портреты и кадры без картинки) */
export const hueOf = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);

/** Один проигрыватель звука на экран: новый звук останавливает прежний; next — что играть дальше, когда этот кончится. */
type Next = (key: string) => { key: string; url: string } | null;
export function usePlayer() {
  const a = useRef<HTMLAudioElement | null>(null);
  const [on, setOn] = useState<string | null>(null);
  const stop = () => { a.current?.pause(); a.current = null; setOn(null); };
  const play = (key: string, url: string, next?: Next) => {
    a.current?.pause();
    const el = new Audio(url);
    a.current = el;
    el.onended = () => {
      if (a.current !== el) return;
      const n = next?.(key);
      if (n) play(n.key, n.url, next); else { a.current = null; setOn(null); }
    };
    el.play().catch(() => toast('Звук не загрузился'));
    setOn(key);
  };
  const toggle = (key: string, url: string, next?: Next) => (on === key ? stop() : play(key, url, next));
  // окно закрыли или ушли со страницы — звук замолкает
  useEffect(() => () => { a.current?.pause(); a.current = null; }, []);
  return { on, play, stop, toggle };
}

/** Видео-петля: играет, только когда play; на паузе стоит. */
export function PlayVideo({ src, play, style, className, loop = true, muted = true }: { src?: string; play: boolean; style?: CSSProperties; className?: string; loop?: boolean; muted?: boolean }) {
  const v = useRef<HTMLVideoElement | null>(null);
  useEffect(() => {
    const el = v.current;
    if (!el) return;
    if (play) el.play().catch(() => {}); else el.pause();
  }, [play]);
  return <video ref={v} src={src} muted={muted} loop={loop} playsInline preload="auto" className={className} style={style} />;
}

/** Видео в стиле программы: щелчок — играть / пауза, на паузе — кнопка по центру. */
export function ClickVideo({ src, loop, auto, style, className }: { src: string; loop?: boolean; auto?: boolean; style?: CSSProperties; className?: string }) {
  const [play, setPlay] = useState(!!loop || !!auto);
  const box = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = box.current?.querySelector('video');
    if (!el || loop) return;
    const end = () => setPlay(false);
    el.addEventListener('ended', end);
    return () => el.removeEventListener('ended', end);
  }, [loop]);
  return (
    <div ref={box} style={{ position: 'relative', cursor: 'pointer' }} onClick={(e) => { e.stopPropagation(); setPlay(!play); }}>
      <PlayVideo src={src} play={play} loop={!!loop} muted={!!loop && !auto} className={className} style={{ display: 'block', ...style }} />
      {!play && <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center' }}>
        <div style={{ width: 48, height: 48, borderRadius: '50%', background: 'rgba(255,255,255,.16)', backdropFilter: 'blur(8px)', display: 'grid', placeItems: 'center' }}><Play size={20} /></div>
      </div>}
    </div>
  );
}

/** Открытие и закрытие всплывающего меню у кнопки: прокрутка страницы, смена размера окна и Esc закрывают только меню. */
function usePopup() {
  const [box, setBox] = useState<DOMRect | null>(null);
  const [btn, setBtn] = useState<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (!box) return;
    const close = () => setBox(null);
    // прокрутка страницы закрывает меню (оно стоит на месте), а прокрутка внутри самого меню — нет
    const onScroll = (e: Event) => { if (!(e.target instanceof Element && e.target.closest('.dd-menu'))) close(); };
    // Esc ловится раньше окон (фаза захвата) и дальше не идёт — окно под меню остаётся открытым
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopImmediatePropagation(); close(); } };
    addEventListener('resize', close); addEventListener('scroll', onScroll, true); addEventListener('keydown', onKey, true);
    return () => { removeEventListener('resize', close); removeEventListener('scroll', onScroll, true); removeEventListener('keydown', onKey, true); };
  }, [box]);
  const z = parseFloat(getComputedStyle(document.documentElement).zoom || '1') || 1;
  return { box, setBox, setBtn, z, flip: () => setBox(box ? null : btn!.getBoundingClientRect()) };
}

/** Выпадающий список в стиле программы (вместо системного <select>) */
type Opt = string | { id: string; label: ReactNode; dot?: string };
/** notr — подписи не переводятся (названия языков пишутся на своём языке) */
export function Select({ options, value, onChange, style, placeholder, notr }: { options: Opt[]; value: string; onChange: (v: string) => void; style?: CSSProperties; placeholder?: string; notr?: boolean }) {
  const norm = options.map((o) => (typeof o === 'string' ? { id: o, label: o as ReactNode, dot: undefined as string | undefined } : o));
  const { box, setBox, setBtn, z, flip } = usePopup();
  const cur = norm.find((o) => o.id === value);
  const pick = (id: string) => { onChange(id); setBox(null); };
  return (
    <>
      <button ref={setBtn} type="button" className={`dd ${box ? 'open' : ''}`} style={style} onClick={flip}>
        {cur?.dot && <i className="dd-dot" style={{ background: cur.dot }} />}
        <span className="ell grow" style={{ textAlign: 'left' }} data-notr={notr || undefined}>{cur?.label ?? placeholder}</span>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" style={{ transform: box ? 'rotate(180deg)' : undefined, transition: 'transform .15s', flexShrink: 0 }}><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {box && createPortal(
        <div className="dd-layer" onMouseDown={() => setBox(null)}>
          <div className="dd-menu" data-notr={notr || undefined} onMouseDown={(e) => e.stopPropagation()}
            style={{ top: box.bottom / z + 6, left: box.left / z, minWidth: box.width / z }}>
            {norm.map((o) => (
              <div key={o.id} className={`dd-opt ${o.id === value ? 'on' : ''}`} onClick={() => pick(o.id)}>
                {o.dot && <i className="dd-dot" style={{ background: o.dot }} />}
                <span className="grow">{o.label}</span>
                {o.id === value && <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--accent-text)" strokeWidth="2.6"><path d="M20 6 9 17l-5-5" /></svg>}
              </div>
            ))}
          </div>
        </div>, document.body)}
    </>
  );
}

/** Выбор цвета в стиле программы (вместо системного окна Windows): палитра + код цвета */
const SWATCHES = ['#FFFFFF', '#F2F2F2', '#FFD84A', '#FFC400', '#FF9F1C', '#FF5A36', '#E0245E', '#FF7AC6',
  '#B45CFF', '#7C5CFF', '#3ED6F0', '#3EE0A1', '#9BE15D', '#8A8F98', '#3A3D46', '#000000'];
export function ColorPick({ value, onChange, label, dim }: { value: string; onChange: (v: string) => void; label: ReactNode; dim?: boolean }) {
  const { box, setBox, setBtn, z, flip } = usePopup();
  const [hex, setHex] = useState(value);
  useEffect(() => setHex(value), [value]);
  const ok = (v: string) => /^#[0-9a-fA-F]{6}$/.test(v);
  return (
    <>
      <button ref={setBtn} type="button" className={`opt cp ${box ? 'on' : ''}`} style={{ opacity: dim ? 0.4 : 1 }} onClick={flip}>
        <i className="cp-sw" style={{ background: value }} /><span className="xs ell">{label}</span>
      </button>
      {box && createPortal(
        <div className="dd-layer" onMouseDown={() => setBox(null)}>
          <div className="dd-menu cp-menu" onMouseDown={(e) => e.stopPropagation()}
            style={{ top: box.bottom / z + 6, left: Math.min(box.left / z, innerWidth / z - 236) }}>
            <div className="cp-grid">
              {SWATCHES.map((c) => <button key={c} type="button" className={`cp-cell ${c.toUpperCase() === value.toUpperCase() ? 'on' : ''}`}
                style={{ background: c }} onClick={() => { onChange(c); setBox(null); }} />)}
            </div>
            <div className="row" style={{ gap: 8, marginTop: 8 }}>
              <i className="cp-sw" style={{ background: ok(hex) ? hex : value, width: 28, height: 28, borderRadius: 8 }} />
              <input className="input mono" value={hex} maxLength={7} style={{ height: 30, fontSize: 12.5 }}
                onChange={(e) => { const v = e.target.value.startsWith('#') ? e.target.value : `#${e.target.value}`; setHex(v.toUpperCase()); if (ok(v)) onChange(v.toUpperCase()); }} />
            </div>
          </div>
        </div>, document.body)}
    </>
  );
}
