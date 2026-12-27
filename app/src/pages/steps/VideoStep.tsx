import { memo, useEffect, useRef, useState, type CSSProperties } from 'react';
import { Play, Pause, CheckCircle2, AlertTriangle, SkipBack, SkipForward, RotateCcw, Clapperboard, Loader2, RefreshCw, Copy,
  FolderOpen, Image as ImageIcon, Music } from 'lucide-react';
import { useApp } from '../../context';
import { api, fileUrl } from '../../api/client';
import { useApi } from '../../api/hooks';
import type { Host } from '../../api/types';
import { ColorPick, Panel, PlayVideo, Portrait, Select, Seg, Toggle, dur, hueOf, toast } from '../../components/ui';
import { Zoomable } from '../../components/Zoom';
import { isBusy } from '../../data/projects';

type Corner = 'tl' | 'tr' | 'bl' | 'br';
interface VOpts { intro: '0' | 'greet' | '15' | '30'; corner: Corner; shape: 'circle' | 'round'; size: 's' | 'm' | 'l'; subs: 'big' | 'karaoke' | 'none';
  music: string; musicVolume: number; transitions: boolean; srt: boolean;
  subFont: string; subSize: number; subColor: string; subHighlight: string; subOutline: string; subOutlineW: number; subBox: boolean; subPos: 'bottom' | 'middle' | 'top' }
interface Item { start: number; end: number; image: string | null; video: string | null }
interface Cue { start: number; end: number; text: string }
interface Word { start: number; end: number; word: string }
interface Layout { ready: boolean; reason?: string; total: number; intro: number; hold: number; gdur: number; fdur: number; wave: number; vend: number; subMargin: number; camera: 'parallax' | 'zoom'; outro: number; bg: string; video: VOpts;
  items: Item[]; cues: Cue[]; words: Word[]; sections: { title: string; start: number }[]; voice: string | null;
  host: { id: string; name: string; portrait: string | null; greeting: string | null; loop: string | null; farewell: string | null } | null;
  checks: [boolean, string][] }
interface Render { file: string | null; seconds?: number; made_at?: number; video?: VOpts; host?: boolean; camera?: string }
interface Pack { titles?: string[]; description?: string; timecodes?: string; tags?: string[]; covers: string[] }
interface Folder { path: string; files: string[] }
type Side = 'host' | 'look' | 'pack' | 'check';
type TextTab = 'title' | 'desc' | 'tc' | 'tags';

const SIZES = { s: 24, m: 32, l: 42 }; // высота ведущего в углу, % от высоты кадра — как в макете и в монтаже
const SHRINK = 1.2; // ведущий уезжает в угол / раскрывается — как в монтаже
const FONTS = ['Arial', 'Segoe UI', 'Impact', 'Bahnschrift', 'Georgia', 'Verdana', 'Tahoma', 'Trebuchet MS', 'Calibri'];
const KEYS = ['intro', 'corner', 'shape', 'size', 'subs', 'music', 'transitions', 'subFont', 'subSize', 'subColor', 'subHighlight', 'subOutline', 'subOutlineW', 'subBox', 'subPos'] as const;
const same = (a?: VOpts, b?: VOpts) => !!a && !!b && KEYS.every((k) => a[k] === b[k]);
const ease = (x: number) => { const c = Math.max(0, Math.min(1, x)); return c * c * (3 - 2 * c); };
const lerp = (a: number, b: number, k: number) => a + (b - a) * k;

/** Шаг «Видео» — как в утверждённом макете: слева просмотр и монтажная лента, справа вкладки Ведущий / Оформление /
 *  Упаковка / Проверка. До сборки — черновой просмотр (голос, сцены, ведущий в выбранном углу, субтитры), после — готовый ролик. */
export default function VideoStep({ pid }: { pid: string }) {
  const { projects, reloadProjects } = useApp();
  const p = projects.find((x) => x.id === pid);
  const busy = isBusy(p);
  const [L, setL] = useState<Layout | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [r, setR] = useState<Render>({ file: null });
  const [pack, setPack] = useState<Pack>({ covers: [] });
  const [dir, setDir] = useState<Folder | null>(null);
  const [vo, setVo] = useState<VOpts | null>(null);
  const [side, setSide] = useState<Side>('host');
  const [textTab, setTextTab] = useState<TextTab>('title');
  const [cover, setCover] = useState(0);
  const [musicName, setMusicName] = useState('');
  const [t, setTState] = useState(0);
  const tRef = useRef(0);
  const setT = (x: number) => { tRef.current = x; setTState(x); };
  const [play, setPlay] = useState(false);
  const media = useRef<HTMLMediaElement | null>(null);
  const saveTimer = useRef<number | undefined>(undefined);
  const hosts = useApi<Host[]>('/api/resources/hosts');
  const ready = (hosts.data ?? []).filter((h) => h.portrait && h.loop);
  const hostId = L?.host?.id ?? 'none';

  // fresh — взять настройки оформления с сервера (после неудачного сохранения), а не оставить те, что на экране
  const load = (fresh = false) => {
    const fail = (e: Error) => toast(e.message);
    api<Layout>(`/api/projects/${pid}/layout`).then((x) => { setL(x); setErr(null); if (x.ready) setVo((v) => (fresh ? x.video : v ?? x.video)); })
      .catch((e: Error) => { setErr(e.message); fail(e); });
    api<Render>(`/api/projects/${pid}/render`).then(setR).catch(fail);
    api<Pack>(`/api/projects/${pid}/pack`).then(setPack).catch(fail);
    api<Folder>(`/api/projects/${pid}/export`).then(setDir).catch(fail);
  };
  useEffect(() => load(), [pid, p?.status, p?.note]); // eslint-disable-line react-hooks/exhaustive-deps

  const final = !!r.file && same(r.video, vo ?? undefined) && !!r.host === !!L?.host && (r.camera ?? 'parallax') === (L?.camera ?? 'parallax');  // готовый ролик соответствует настройкам
  const src = final && r.file ? `${fileUrl(r.file)}&v=${r.made_at ?? 0}` : null;
  const total = final ? (r.seconds ?? L?.total ?? 0) : (L?.total ?? 0);

  // время — из играющего звука/видео
  useEffect(() => {
    if (!play) return;
    let raf = 0;
    // 15 раз в секунду хватает для ленты и субтитров; 60 перерисовок в секунду заставляли проигрыватель мигать
    let last = performance.now();
    const tick = (now: number) => {
      const m = media.current;
      const dt = (now - last) / 1000; last = now;
      // голос кончился, а ведущий ещё машет — время черновика идёт дальше само
      const cur = m && m.ended ? Math.min(total, tRef.current + dt) : m?.currentTime ?? tRef.current;
      if (Math.abs(cur - tRef.current) >= 1 / 15 || (m?.ended && cur !== tRef.current)) setT(cur);
      if (m?.ended && cur >= total) { setPlay(false); return; }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [play]);
  const [seekId, setSeekId] = useState(0);
  const seek = (x: number) => { const v = Math.max(0, Math.min(total, x)); setT(v); setSeekId((k) => k + 1); if (media.current) media.current.currentTime = v; };
  const toggle = () => {
    const m = media.current;
    if (!m) { toast('Нет звука для просмотра'); return; }
    if (play) { m.pause(); setPlay(false); } else { m.currentTime = tRef.current; m.play().then(() => setPlay(true)).catch(() => toast('Не воспроизводится')); }
  };

  const save = async (patch: Partial<VOpts> & { host?: string }) => {
    if (vo) setVo({ ...vo, ...patch } as VOpts);
    try {
      const res = await api<{ video: VOpts }>(`/api/projects/${pid}/video`, { method: 'PATCH', json: patch });
      setVo(res.video);
      if (patch.host !== undefined || patch.intro !== undefined) load();
    } catch (e) { toast((e as Error).message); load(true); }
  };
  // цвет и размер меняются плавно (ползунок, палитра) — сразу видно в просмотре, сохраняется через мгновение
  const saveSoon = (patch: Partial<VOpts>) => {
    setVo((v) => (v ? { ...v, ...patch } : v));
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => save(patch), 350);
  };
  const run = async (path: string, ok: string, json?: unknown) => {
    try { await api(path, { method: 'POST', json }); toast(ok); reloadProjects(); } catch (e) { toast((e as Error).message); }
  };
  const pickMusic = async () => {
    try { const m = await api<{ music: string | null; name?: string }>(`/api/projects/${pid}/music`, { method: 'POST' });
      if (m.music) { setMusicName(m.name ?? ''); save({ music: m.music }); } } catch (e) { toast((e as Error).message); }
  };
  const openDir = async () => { try { setDir(await api<Folder>(`/api/projects/${pid}/export/open`, { method: 'POST' })); } catch (e) { toast((e as Error).message); } };
  const copy = (s: string) => { navigator.clipboard.writeText(s).then(() => toast('Скопировано')).catch(() => toast('Не скопировалось')); };

  if (!L) return <Panel className="glow" title="Видео">{err
    ? <div className="col sm" style={{ alignItems: 'center', gap: 12, padding: '80px 0' }}><AlertTriangle size={26} color="var(--red)" /><span>{err}</span>
      <button className="btn" onClick={() => load()}><RotateCcw size={14} />Повторить</button></div>
    : <div className="row muted sm" style={{ justifyContent: 'center', gap: 8, padding: '80px 0' }}><Loader2 size={16} className="spin" />Загружаю раскладку ролика</div>}</Panel>;
  if (!L.ready || !vo) return <Panel className="glow" title="Видео"><div className="col muted sm" style={{ alignItems: 'center', gap: 12, padding: '80px 0' }}><Clapperboard size={26} />{L.reason}</div></Panel>;

  // --- что в кадре в момент t (черновой просмотр)
  const intro = L.host ? L.intro : 0;
  const inIntro = t < intro;
  const inOutro = !!L.host && L.fdur > 0 && t >= L.outro;
  const item = L.items.find((x) => t >= x.start && t < x.end) ?? L.items[L.items.length - 1];
  const idx = item ? L.items.indexOf(item) : 0;
  const cue = L.cues.find((c) => t >= c.start && t <= c.end);
  const cueWords = cue ? L.words.filter((w) => w.start >= cue.start - 0.05 && w.end <= cue.end + 0.05) : [];
  // ведущий: на весь экран во вступлении → плавно уезжает в угол (SHRINK с) → перед прощанием раскрывается обратно
  const hp = SIZES[vo.size];
  const cw = hp * 9 / 16, ch = hp;                      // сторона квадрата в % ширины / высоты кадра
  const cx = vo.corner.endsWith('l') ? 2.5 : 97.5 - cw, cy = vo.corner.startsWith('t') ? 4 : 96 - ch;
  // full: 1 — ведущий на весь экран, 0 — в углу; между ними плавный переход
  const full = !L.host ? null : inIntro || inOutro ? 1
    : intro > 0 && t < intro + SHRINK ? 1 - ease((t - intro) / SHRINK)
    : L.fdur > 0 && t > L.outro - SHRINK ? ease((t - (L.outro - SHRINK)) / SHRINK) : 0;
  const k = full === null ? 1 : 1 - full;               // 0 — весь экран, 1 — в углу
  const endR = vo.shape === 'circle' ? 50 : 12.5;
  const hostStyle: CSSProperties = {
    left: `${lerp(0, cx, k)}%`, top: `${lerp(0, cy, k)}%`, width: `${lerp(100, cw, k)}%`, height: `${lerp(100, ch, k)}%`,
    borderRadius: `${lerp(0, endR, k)}%`, transition: 'none', overflow: 'hidden',
    border: k > 0.98 ? '3px solid rgba(255,255,255,.8)' : 'none', boxShadow: k < 0.02 ? 'none' : undefined,
  };
  const inner: CSSProperties = { width: '100%', height: '100%', objectFit: 'cover', display: 'block' };
  // субтитры — как в монтаже: шрифт, размер (px при 1080p), цвета, обводка, подложка, место, поля в обход ведущего
  const px = (v: number) => `calc(min(100cqh, 100cqw * 9 / 16) * ${v / 1080})`;
  const mPct = ((L.host && (full ?? 0) < 0.5 ? L.subMargin : 120) / 1920) * 100; // ведущий на весь экран — строка во всю ширину
  const capStyle: CSSProperties = {
    left: `${mPct}%`, right: `${mPct}%`, fontFamily: `"${vo.subFont}", Arial, sans-serif`, fontSize: px(vo.subSize), lineHeight: 1.18,
    textShadow: 'none', fontWeight: vo.subFont === 'Impact' ? 400 : 800, zIndex: 5,
    ...(vo.subPos === 'bottom' ? { bottom: '6.5%', top: 'auto' } : vo.subPos === 'top' ? { top: '6.5%', bottom: 'auto' } : { top: '50%', bottom: 'auto', transform: 'translateY(-50%)' }),
  };
  const capInner: CSSProperties = vo.subBox
    ? { background: `${vo.subOutline}b0`, padding: `0 ${px(10)}`, boxDecorationBreak: 'clone', WebkitBoxDecorationBreak: 'clone', color: vo.subColor }
    : { color: vo.subColor, WebkitTextStroke: `${px(vo.subOutlineW * 2)} ${vo.subOutline}`, paintOrder: 'stroke fill' };
  const fullStyle: CSSProperties = { position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover' };
  const mins = Math.max(1, Math.floor(total / 60));
  const marks = Array.from({ length: Math.min(8, mins + 1) }, (_, i) => Math.round(i * mins / Math.min(7, mins)) * 60).filter((x, i, a) => x <= total && a.indexOf(x) === i);
  const texts: Record<TextTab, string> = { title: (pack.titles ?? []).join('\n'), desc: pack.description ?? '', tc: pack.timecodes ?? '', tags: (pack.tags ?? []).join(', ') };

  return (
    <div className="layout" style={{ gridTemplateColumns: 'minmax(0,1fr) 400px', height: '100%' }}>
      <section className="panel glow" style={{ padding: 16, gap: 14 }}>
        <div className="player-wrap">
          <div className="player">
            {src ? <FinalVideo key={src} src={src} media={media} onEnded={() => setPlay(false)} />
              : <>
                {L.voice && <audio ref={(el) => { media.current = el; }} src={fileUrl(L.voice)} onEnded={() => { if (L.total - L.vend < 0.3) setPlay(false); }} preload="auto" />}
                {/* предыдущая, текущая и следующая сцены уже загружены и лежат слоями — смена без чёрного кадра */}
                {[L.items[idx - 1], item, L.items[idx + 1]].map((it, k) => it && (it.video
                  ? <PlayVideo key={`v${it.video}`} src={fileUrl(it.video)} play={play && k === 1}
                      style={{ ...fullStyle, opacity: k === 1 && !inIntro && !inOutro ? 0.9999 : 0, zIndex: k === 1 ? 1 : 0 }} />
                  : it.image ? <img key={`i${it.image}`} src={fileUrl(it.image, 1280)} alt="" decoding="async"
                      style={{ ...fullStyle, opacity: k === 1 && !inIntro && !inOutro ? 1 : 0, zIndex: k === 1 ? 1 : 0 }} /> : null))}
                {L.host && full !== null && (
                  <div className="host" style={hostStyle}>
                    {/* петля всегда снизу; приветствие и прощание — поверх неё, без пересоздания элементов */}
                    <PlayVideo key="loop" src={fileUrl(L.host.loop)} play={play} style={{ ...inner, position: 'absolute', inset: 0 }} />
                    {L.host.greeting && <HostClip src={fileUrl(L.host.greeting)} at={t} from={0} visible={inIntro && t < L.gdur} play={play} seekId={seekId} />}
                    {L.host.farewell && <HostClip src={fileUrl(L.host.farewell)} at={t} from={L.wave} visible={inOutro && t >= L.wave} play={play} seekId={seekId} />}
                  </div>
                )}
                {vo.subs !== 'none' && cue && (
                  <div className="cap" style={capStyle}><span style={capInner}>{vo.subs === 'karaoke' && cueWords.length
                    ? cueWords.map((w, i) => <span key={i} style={{ color: t >= w.start ? vo.subHighlight : vo.subColor }}>{w.word} </span>)
                    : cue.text}</span></div>
                )}
                <span className="tag" style={{ position: 'absolute', top: 12, right: 12, zIndex: 5 }}>
                  {inIntro ? 'Вступление · ведущий' : inOutro ? 'Прощание' : `Сцена ${idx + 1} из ${L.items.length}`}{' · черновой просмотр'}</span>
              </>}
          </div>
        </div>

        <div className="row">
          <button className="btn ghost icon" onClick={() => seek(0)} title="В начало"><RotateCcw size={15} /></button>
          <button className="btn ghost icon" onClick={() => seek(tRef.current - 10)}><SkipBack size={16} /></button>
          <button className="btn primary icon" style={{ borderRadius: '50%', width: 42, height: 42 }} onClick={toggle}>{play ? <Pause size={18} /> : <Play size={18} />}</button>
          <button className="btn ghost icon" onClick={() => seek(tRef.current + 10)}><SkipForward size={16} /></button>
          <span className="mono" style={{ marginLeft: 6 }}>{dur(Math.round(t))} <span className="muted">/ {dur(Math.round(total))}</span></span>
          <span className="grow" />
          {busy ? <span className="row sm muted" style={{ gap: 8 }}><Loader2 size={15} className="spin" />{p?.note}</span>
            : <span className="xs muted">{final ? 'готовый ролик' : r.file ? 'настройки изменены — пересоберите ролик' : 'ролик ещё не собран'}</span>}
        </div>

        <div style={{ position: 'relative', cursor: 'pointer' }} onClick={(e) => { const rc = e.currentTarget.getBoundingClientRect(); const x0 = rc.left + 70; seek(((e.clientX - x0) / (rc.right - x0)) * total); }}>
          <div className="ruler">{marks.map((m) => <span key={m} style={{ left: `${(m / total) * 100}%` }}>{dur(m)}</span>)}</div>
          <div className="row" style={{ gap: 10, marginBottom: 5 }}>
            <span className="xs muted" style={{ width: 60 }}>Сцены</span>
            <div className="grow" style={{ display: 'flex', gap: 2, height: 36, position: 'relative' }}>
              {intro > 0 && <div style={{ width: `${(intro / total) * 100}%`, borderRadius: 5, background: 'linear-gradient(90deg,#b45cff,#7c5cff)' }} />}
              {L.items.map((s, i) => <div key={i} style={{ width: `${((s.end - s.start) / total) * 100}%`, height: '100%', borderRadius: 5, overflow: 'hidden', background: '#111',
                outline: i === idx && !inIntro ? '2px solid var(--accent-text)' : 'none', outlineOffset: -2 }}>
                {s.image ? <img src={fileUrl(s.image, 160)} alt="" loading="lazy" style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
                  : <div style={{ width: '100%', height: '100%', background: 'rgba(62,214,240,.3)' }} />}</div>)}
            </div>
          </div>
          <div className="row" style={{ gap: 10, marginBottom: 5 }}>
            <span className="xs muted" style={{ width: 60 }}>Ведущий</span>
            <div className="track grow">
              {L.host && intro > 0 && <div className="c" style={{ left: 0, width: `${(intro / total) * 100}%`, background: 'linear-gradient(90deg,#b45cff,#7c5cff)' }}>крупно</div>}
              {L.host && <div className="c" style={{ left: `calc(${(intro / total) * 100}% + 2px)`, right: L.fdur ? `${((total - L.outro) / total) * 100}%` : 0, background: 'rgba(139,108,255,.25)' }}>в углу · {vo.shape === 'circle' ? 'круг' : 'скруглённый'}</div>}
              {L.host && L.fdur > 0 && <div className="c" style={{ right: 0, width: `${((total - L.outro) / total) * 100}%`, background: 'linear-gradient(90deg,#7c5cff,#b45cff)' }}>прощание</div>}
              {!L.host && <div className="c" style={{ left: 0, width: '100%', background: 'rgba(var(--fg),.06)' }}>без ведущего</div>}
            </div>
          </div>
          {(['Голос', 'Субтитры', 'Музыка'] as const).map((n) => (
            <div key={n} className="row" style={{ gap: 10, marginBottom: 5 }}>
              <span className="xs muted" style={{ width: 60 }}>{n}</span>
              <div className="track grow">
                {n === 'Голос' && <div className="wave" style={{ position: 'absolute', inset: '3px 4px', height: 'auto' }}>{Array.from({ length: 140 }, (_, i) => <i key={i} className="p" style={{ height: `${25 + Math.abs(Math.sin(i * 0.5) * 50 + Math.sin(i * 0.13) * 25)}%`, opacity: 0.7 }} />)}</div>}
                {n === 'Субтитры' && <div className="c" style={{ left: 0, width: '100%', background: 'rgba(255,193,77,.25)' }}>{vo.subs === 'none' ? 'выключены' : `${L.words.length.toLocaleString('ru-RU')} слов · ${vo.subs === 'karaoke' ? 'караоке' : 'крупные'} · синхронно с голосом`}</div>}
                {n === 'Музыка' && <div className="c" style={{ left: 0, width: '100%', background: vo.music ? 'rgba(62,224,161,.2)' : 'rgba(255,255,255,.05)' }}>{vo.music ? `${musicName || 'своя музыка'} · тише под голос` : 'без музыки'}</div>}
              </div>
            </div>
          ))}
          <div className="playhead" style={{ left: `calc(70px + (100% - 70px) * ${total ? t / total : 0})`, top: 14 }} />
        </div>
      </section>

      <Panel title={<Seg value={side} onChange={setSide} options={[{ id: 'host', label: 'Ведущий' }, { id: 'look', label: 'Оформление' }, { id: 'pack', label: 'Упаковка' }, { id: 'check', label: 'Проверка' }]} />}
        footer={<div className="col" style={{ gap: 8, width: '100%' }}>
          <button className="btn primary block" disabled={busy} onClick={() => run(`/api/projects/${pid}/render`, 'Монтаж начался')}>
            {busy ? <Loader2 size={16} className="spin" /> : r.file ? <RefreshCw size={16} /> : <Clapperboard size={16} />}{r.file ? 'Пересобрать ролик' : 'Собрать ролик'}</button>
          <button className="btn block" onClick={openDir}><FolderOpen size={15} />Открыть папку проекта</button>
        </div>}>
        {side === 'host' && <div className="col" style={{ gap: 20 }}>
          <div><span className="label">Кто ведёт</span>
            <div className="grid" style={{ gridTemplateColumns: 'repeat(4, 1fr)', gap: 8 }}>
              {[...ready.map((h) => ({ id: h.id, name: h.name, portrait: h.portrait as string | null })), { id: 'none', name: 'Без', portrait: null }].map((a) => (
                <div key={a.id} className={`opt ${hostId === a.id ? 'on' : ''}`} style={{ alignItems: 'center', padding: 8 }} onClick={() => save({ host: a.id })}>
                  {a.portrait ? <div style={{ width: 38, height: 38, borderRadius: '50%', backgroundImage: `url("${fileUrl(a.portrait, 120)}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} />
                    : <Portrait name={a.name} hue={hueOf(a.name)} size={38} />}
                  <span className="xs ell" style={{ maxWidth: '100%' }}>{a.name}</span>
                </div>
              ))}
            </div>
          </div>
          {L.host && <>
            <div><span className="label">Вступление на весь экран</span>
              <div className="full-seg seg-even"><Seg value={vo.intro === '0' ? '0' : 'greet'} onChange={(v) => { save({ intro: v }); seek(0); }}
                options={[{ id: '0', label: 'Нет' }, { id: 'greet', label: `Пока здоровается${L.intro ? ` · ${Math.round(L.intro)} с` : ''}` }]} /></div>
            </div>
            <div><span className="label">Потом — в углу</span>
              <div className="row full-seg" style={{ gap: 14, alignItems: 'flex-start' }}>
                <div className="corners">
                  {(['tl', 'tr', 'bl', 'br'] as Corner[]).map((k) => (
                    <button key={k} className={vo.corner === k ? 'on' : ''} onClick={() => { save({ corner: k }); seek(intro + 2); }}>
                      <i style={{ [k.startsWith('t') ? 'top' : 'bottom']: 5, [k.endsWith('l') ? 'left' : 'right']: 5, borderRadius: vo.shape === 'circle' ? '50%' : 3 }} />
                    </button>
                  ))}
                </div>
                <div className="col grow" style={{ gap: 10 }}>
                  <div className="full-seg seg-even"><Seg value={vo.shape} onChange={(v) => save({ shape: v })} options={[{ id: 'circle', label: 'Круг' }, { id: 'round', label: 'Скруглённый' }]} /></div>
                  <div className="full-seg seg-even"><Seg value={vo.size} onChange={(v) => save({ size: v })} options={[{ id: 's', label: 'S' }, { id: 'm', label: 'M' }, { id: 'l', label: 'L' }]} /></div>
                </div>
              </div>
            </div>
          </>}
        </div>}

        {side === 'look' && <div className="col" style={{ gap: 18 }}>
          <div><span className="label">Движение картинок</span>
            <div className="full-seg seg-even"><Seg value={L.camera} onChange={async (v) => {
              setL({ ...L, camera: v });
              try { await api(`/api/projects/${pid}/video`, { method: 'PATCH', json: { camera: v } }); load(); } catch (e) { toast((e as Error).message); load(); }
            }} options={[{ id: 'parallax', label: 'Параллакс 2.5D' }, { id: 'zoom', label: 'Наезд' }]} /></div>
          </div>
          <div><span className="label">Субтитры</span>
            <div className="grid" style={{ gridTemplateColumns: 'repeat(3,1fr)', gap: 8 }}>
              {([['big', 'Крупные'], ['karaoke', 'Караоке'], ['none', 'Без них']] as const).map(([id, n]) => (
                <div key={id} className={`opt ${vo.subs === id ? 'on' : ''}`} style={{ alignItems: 'center' }} onClick={() => save({ subs: id })}>
                  <span style={{ fontWeight: 800, fontSize: 13 }}>{id === 'none' ? '—' : id === 'karaoke' ? <>Аа <em style={{ color: '#ffd84a', fontStyle: 'normal' }}>Бб</em></> : 'Аа Бб'}</span>
                  <span className="xs">{n}</span>
                </div>
              ))}
            </div>
          </div>
          <div className="col" style={{ gap: 12, opacity: vo.subs === 'none' ? 0.4 : 1, pointerEvents: vo.subs === 'none' ? 'none' : 'auto' }}>
            <div className="grid" style={{ gridTemplateColumns: '64px minmax(0,1fr)', gap: '10px 8px', alignItems: 'center' }}>
              <span className="xs muted">Шрифт</span>
              <Select value={vo.subFont} onChange={(v) => save({ subFont: v })} style={{ width: '100%' }}
                options={FONTS.map((f) => ({ id: f, label: <span style={{ fontFamily: `"${f}"` }}>{f}</span> }))} />
              <span className="xs muted">Размер</span>
              <div className="row" style={{ gap: 10 }}>
                <input type="range" min={36} max={90} step={2} value={vo.subSize} onChange={(e) => saveSoon({ subSize: +e.target.value })} style={{ flex: 1, minWidth: 0, ['--fill' as string]: `${((vo.subSize - 36) / 54) * 100}%` }} />
                <span className="xs mono" style={{ width: 22, textAlign: 'right' }}>{vo.subSize}</span></div>
            </div>
            <div className="grid" style={{ gridTemplateColumns: '64px minmax(0,1fr)', gap: 8, alignItems: 'center' }}>
              <span className="xs muted">Цвет</span>
              <div className="grid" style={{ gridTemplateColumns: 'repeat(3,minmax(0,1fr))', gap: 6 }}>
              {([['subColor', 'Текст'], ['subHighlight', 'Слово'], ['subOutline', vo.subBox ? 'Плашка' : 'Контур']] as const).map(([key, n]) => (
                <ColorPick key={key} value={vo[key]} label={n} dim={key === 'subHighlight' && vo.subs !== 'karaoke'}
                  onChange={(c) => save({ [key]: c } as Partial<VOpts>)} />
              ))}
              </div>
            </div>
            <div className="grid" style={{ gridTemplateColumns: '64px minmax(0,1fr)', gap: '10px 8px', alignItems: 'center' }}>
              <span className="xs muted">Обводка</span>
              <div className="full-seg seg-even"><Seg value={vo.subBox ? 'box' : String(vo.subOutlineW)} onChange={(v) => save(v === 'box' ? { subBox: true } : { subBox: false, subOutlineW: +v })}
                options={[{ id: '0', label: 'Нет' }, { id: '2', label: 'Тонкая' }, { id: '4', label: 'Толстая' }, { id: 'box', label: 'Плашка' }]} /></div>
              <span className="xs muted">Место</span>
              <div className="full-seg seg-even"><Seg value={vo.subPos} onChange={(v) => save({ subPos: v })}
                options={[{ id: 'top', label: 'Сверху' }, { id: 'middle', label: 'По центру' }, { id: 'bottom', label: 'Снизу' }]} /></div>
            </div>
          </div>
          <div><span className="label">Музыка</span>
            <div className="row" style={{ gap: 8 }}>
              <div className="list-item grow" style={{ cursor: 'default', border: '1px solid var(--line)' }}><Music size={15} className="muted" />
                <span className="sm ell grow">{vo.music ? (musicName || 'своя музыка') : 'Без музыки'}</span></div>
              <button className="btn" onClick={pickMusic}>{vo.music ? 'Другая' : 'Выбрать'}</button>
              {vo.music && <button className="btn ghost" onClick={() => save({ music: '' })}>Убрать</button>}
            </div>
          </div>
          <div className="row sm"><span className="grow">Плавные переходы между сценами</span><Toggle on={vo.transitions} onChange={(v) => save({ transitions: v })} /></div>
          <div className="row sm"><span className="grow">Файл субтитров .srt рядом с видео</span><Toggle on={vo.srt} onChange={(v) => save({ srt: v })} /></div>
        </div>}

        {side === 'pack' && <div className="col" style={{ gap: 12 }}>
          <div className="row"><span className="label grow" style={{ margin: 0 }}>Обложки</span>
            <button className="btn small" disabled={busy} onClick={() => pack.covers.length
              ? run(`/api/projects/${pid}/pack`, `Flow перерисует обложку ${cover + 1}`, { covers: [cover] })
              : run(`/api/projects/${pid}/pack`, 'Claude пишет упаковку, Flow рисует обложки')}><RefreshCw size={14} />{pack.covers.length ? `Перерисовать ${cover + 1}-ю` : 'Сделать'}</button></div>
          {pack.covers[cover]
            ? <Zoomable src={fileUrl(pack.covers[cover]) ?? ''}><img src={fileUrl(pack.covers[cover])} alt="" style={{ width: '100%', aspectRatio: '16/9', objectFit: 'cover', borderRadius: 10, display: 'block' }} /></Zoomable>
            : <div className="shot" style={{ aspectRatio: '16/9', display: 'grid', placeItems: 'center' }}><ImageIcon size={20} className="muted" /></div>}
          <div className="grid" style={{ gridTemplateColumns: 'repeat(3,1fr)', gap: 6 }}>
            {[0, 1, 2].map((i) => <div key={i} onClick={() => setCover(i)} style={{ cursor: 'pointer', borderRadius: 7, overflow: 'hidden', outline: cover === i ? '2px solid #c4b2ff' : '1px solid var(--line)', aspectRatio: '16/9', background: '#111' }}>
              {pack.covers[i] && <img src={fileUrl(pack.covers[i], 360)} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />}</div>)}
          </div>
          <div className="row" style={{ gap: 8 }}>
            <div className="full-seg seg-even grow"><Seg value={textTab} onChange={setTextTab} options={[{ id: 'title', label: 'Название' }, { id: 'desc', label: 'Описание' }, { id: 'tc', label: 'Тайм-коды' }, { id: 'tags', label: 'Теги' }]} /></div>
            <button className="btn icon" title="Копировать" disabled={!texts[textTab]} onClick={() => copy(texts[textTab])}><Copy size={15} /></button>
          </div>
          {/* постоянная высота — при смене вкладки ничего не прыгает */}
          <div className="sm" style={{ whiteSpace: 'pre-wrap', lineHeight: 1.5, padding: '10px 12px', borderRadius: 10, background: 'var(--surface-2)', height: 170, overflow: 'auto', flexShrink: 0 }}>
            {textTab === 'title' && pack.titles?.length
              ? pack.titles.map((s, i) => <div key={s} className="row" style={{ gap: 8, padding: '3px 0', cursor: 'pointer', alignItems: 'flex-start' }} onClick={() => copy(s)} title="Скопировать">
                  <span className="xs muted" style={{ width: 14, flexShrink: 0 }}>{i + 1}</span><span className="grow">{s}</span></div>)
              : texts[textTab] || <span className="muted">—</span>}
          </div>
        </div>}

        {side === 'check' && <div className="col" style={{ gap: 12 }}>
          {L.checks.map(([ok, l]) => <div key={l} className="row sm">{ok ? <CheckCircle2 size={16} color="var(--green)" /> : <AlertTriangle size={16} color="var(--amber)" />}{l}</div>)}
          <div className="col" style={{ gap: 6, marginTop: 8, paddingTop: 12, borderTop: '1px solid var(--line)' }}>
            <span className="label" style={{ margin: 0 }}>В папке проекта</span>
            {dir?.files.length ? dir.files.map((f) => <div key={f} className="row sm" style={{ gap: 8 }}><CheckCircle2 size={14} color="var(--green)" />{f}</div>)
              : <span className="xs muted">пусто</span>}
          </div>
        </div>}
      </Panel>
    </div>
  );
}

/** Готовый ролик: отдельный элемент, который перерисовки страницы не трогают (иначе проигрыватель мигает). */
const FinalVideo = memo(function FinalVideo({ src, media, onEnded }: { src: string; media: { current: HTMLMediaElement | null }; onEnded: () => void }) {
  const end = useRef(onEnded);
  end.current = onEnded;
  return <video ref={(el) => { media.current = el; }} src={src} preload="auto" playsInline onEnded={() => end.current()}
    style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', background: '#000' }} />;
});

/** Видео ведущего поверх петли (приветствие, прощание): время подгоняется только при перемотке и запуске. */
function HostClip({ src, at, from, visible, play, seekId }: { src?: string; at: number; from: number; visible: boolean; play: boolean; seekId: number }) {
  const v = useRef<HTMLVideoElement | null>(null);
  const atRef = useRef(at);
  atRef.current = at;
  useEffect(() => {
    const el = v.current;
    if (!el) return;
    el.currentTime = Math.max(0, atRef.current - from);
    if (play && visible) el.play().catch(() => {}); else el.pause();
  }, [seekId, play, visible, from]);
  return <video ref={v} src={src} muted playsInline preload="auto"
    style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', opacity: visible ? 0.9999 : 0 }} />;
}
