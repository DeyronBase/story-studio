import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, Rocket, Search, Mic, Sparkles, Loader2, Radar, Play, Square, Upload, Plus, Star } from 'lucide-react';
import { useApp } from '../context';
import { fileUrl } from '../api/client';
import type { Host, Settings, Style } from '../api/types';
import { Panel, Seg, Select, Tag, Toggle, fmt, toast, usePlayer } from '../components/ui';
import { api } from '../api/client';
import { useApi } from '../api/hooks';
import { StoryCard } from '../components/cards';
import { VoiceModal, useLangs } from './Voices';
import ImportModal from './ImportModal';

type Len = '12' | '20' | '40' | '60';
const wsteps = ['История', 'Оформление', 'Запуск'];

const BG = [['images', 'Картинки сцен', 'бесплатно'], ['mixed', 'Картинки + видео', ''], ['loops', 'Только видео-петли', ''], ['video', 'Свой видеофайл', 'на весь рассказ']] as const;

/** Карточка с примером: картинка-обложка, при наведении мыши проигрывается ролик. */
function PreviewTile({ src, poster, title, sub, on, onClick, empty, fill }: { src?: string | null; poster?: string | null; title?: string; sub?: string; on?: boolean;
  onClick?: () => void; empty?: string; fill?: boolean }) {
  const v = useRef<HTMLVideoElement | null>(null);
  const media = src
    ? <video ref={v} src={fileUrl(src)} poster={poster ? fileUrl(poster) : undefined} muted loop playsInline preload="metadata"
        style={{ width: '100%', height: fill ? '100%' : undefined, aspectRatio: fill ? undefined : '16/9', objectFit: 'cover', borderRadius: 10, display: 'block', background: '#000' }} />
    : <div className="shot" style={{ aspectRatio: fill ? undefined : '16/9', height: fill ? '100%' : undefined, display: 'grid', placeItems: 'center' }}>
        <span className="xs muted" style={{ textAlign: 'center', padding: 8 }}>{empty ?? ''}</span></div>;
  const hover = { onMouseEnter: () => { v.current?.play().catch(() => {}); }, onMouseLeave: () => { if (v.current) { v.current.pause(); v.current.currentTime = 0; } } };
  if (fill) return <div style={{ flex: 1, minHeight: 0 }} {...hover}>{media}</div>;
  return (
    <div className={`tile ${on ? 'on' : ''}`} onClick={onClick} style={{ padding: 8, gap: 8 }} {...hover}>
      {media}
      <div className="col" style={{ gap: 1, minWidth: 0 }}><span className="sm b ell">{title}</span>{sub && <span className="xs muted ell">{sub}</span>}</div>
    </div>
  );
}

export default function NewProject({ storyId }: { storyId?: string }) {
  const { stories, back, openProject, projects, reloadProjects, reloadStories, directions, go, setSearch } = useApp();
  const [reviewScript, setReviewScript] = useState(true);
  const [reviewExport, setReviewExport] = useState(false);
  const [adapt, setAdapt] = useState('');  // своя адаптация сюжета; пусто — строго по истории
  const [busy, setBusy] = useState(false);
  const prefs = useApi<Settings>('/api/settings');
  // длина и проверка сценария — по умолчанию из Настройки → Видео
  useEffect(() => {
    if (!prefs.data) return;
    setLen((({ '18-22': '20', '10-12': '12' } as Record<string, string>)[prefs.data.video_length] ?? prefs.data.video_length) as Len);
    setChannel(prefs.data.channel_name);
    setReviewScript(prefs.data.review_script);
    setReviewExport(prefs.data.review_export);
    setLang((l) => l || prefs.data!.channel_language || 'ru');
  }, [prefs.data]);
  const [n, setN] = useState(storyId ? 1 : 0);
  const [sel, setSel] = useState<string[]>(storyId ? [storyId] : []);
  const [own, setOwn] = useState(false);
  const story = sel[0] ?? '';
  const [dir, setDir] = useState('');
  const [picking, setPicking] = useState(false);
  const [q, setQ] = useState('');
  // язык ролика: сценарий, озвучка, субтитры, названия, описание и обложки; голоса — только этого языка
  const langs = useLangs();
  const [lang, setLang] = useState('');
  const [addVoice, setAddVoice] = useState(false);
  const voices = useApi<{ default: string; items: { id: string; name: string; model: string; preview?: string; gender?: string; age?: string; favorite?: boolean }[] }>(lang ? `/api/voices?language=${lang}` : null, [lang]);
  const langLabel = langs.find((l) => l.id === lang)?.label ?? lang;
  const [picked, setPicked] = useState('');
  const voice = (picked && voices.data?.items.some((v) => v.id === picked) ? picked : '')
    || (voices.data?.items.some((v) => v.id === voices.data?.default) ? voices.data.default : '') || voices.data?.items[0]?.id || '';
  const hosts = useApi<Host[]>('/api/resources/hosts');
  const styles = useApi<Style[]>('/api/resources/styles');
  const [style, setStyle] = useState('auto');
  const [avatar, setAvatar] = useState('none');
  const [len, setLen] = useState<Len>('20');
  const [channel, setChannel] = useState('');
  const [aspect, setAspect] = useState<'16:9' | '9:16'>('16:9');
  const [camera, setCamera] = useState<'parallax' | 'zoom'>('parallax');
  const [bg, setBg] = useState<'images' | 'mixed' | 'loops' | 'video'>('images');
  const [bgLoops, setBgLoops] = useState(3);
  const [bgFile, setBgFile] = useState<{ path: string; name: string; seconds: number; width: number; height: number; thumb?: string | null } | null>(null);
  const loopCost = 10;  // видео фона — всегда Veo 3.1 Lite (Omni Flash — только ведущему)
  const prev = useApi<Record<string, string | null>>('/api/resources/previews');
  const camOff = bg === 'loops' || bg === 'video';  // камера движется только по картинкам
  const [sex, setSex] = useState<'' | 'male' | 'female'>('');
  const player = usePlayer();
  // ведущий по умолчанию — первый готовый (портрет и петля есть)
  useEffect(() => {
    const ready = (hosts.data ?? []).find((h) => h.portrait && h.loop);
    if (ready) setAvatar((a) => (a === 'none' ? ready.id : a));
  }, [hosts.data]);
  const pickVideo = async () => {
    try { const r = await api<{ path: string; name: string; seconds: number; width: number; height: number; thumb?: string | null }>('/api/projects/pick-video', { method: 'POST' }); if (r.path) setBgFile(r); }
    catch (e) { toast((e as Error).message); }
  };
  const s = stories.find((x) => x.id === story);
  const chosen = sel.map((id) => stories.find((x) => x.id === id)).filter(Boolean) as typeof stories;
  const minutes = Math.round(chosen.reduce((m, x) => m + x.minutes, 0));
  const range = ({ '12': [11, 13], '20': [18, 22], '40': [37, 43], '60': [55, 65] } as Record<Len, number[]>)[len];
  const toggle = (id: string) => setSel((l) => l.includes(id) ? l.filter((x) => x !== id) : [...l, id]);
  // подбор: одна длинная история или сборник одного направления — без растягивания
  const autoPick = async () => {
    setPicking(true);
    try {
      const r = await api<{ stories: { id: string }[]; minutes: number; enough: boolean }>('/api/projects/pick', { method: 'POST', json: { length: len, directionId: dir || null } });
      setSel(r.stories.map((x) => x.id));
      if (!r.stories.length) toast('Свободных историй нет — запустите поиск');
      else if (!r.enough) toast(`Набралось только ≈ ${Math.round(r.minutes)} мин — найдите ещё истории или выберите длительность короче`);
    } catch (e) { toast((e as Error).message); } finally { setPicking(false); }
  };
  const pool = stories.filter((x) => !projects.some((p) => p.storyId === x.id) && x.status !== 'rejected' && x.status !== 'produced' && (!q || `${x.title} ${x.titleEn ?? ''}`.toLowerCase().includes(q.toLowerCase()))).sort((a, b) => b.score - a.score);

  return (
    <div className="page">
      {own && <ImportModal onClose={() => setOwn(false)} onAdded={(id) => setSel([id])} />}
      <div className="stepper">
        {wsteps.map((t, i) => (
          <button key={t} className={`step ${i < n ? 'done' : ''} ${i === n ? 'on' : ''}`} onClick={() => (i === 0 || story) && setN(i)}>
            <span className="n">{i < n ? <Check size={13} /> : i + 1}</span><span className="t">{t}</span>
          </button>
        ))}
      </div>

      {n === 0 && <>
        <div className="toolbar" style={{ gap: 12, flexWrap: 'wrap' }}>
          <Seg value={len} onChange={setLen} options={[{ id: '12', label: '12 мин' }, { id: '20', label: '20 мин' }, { id: '40', label: '40 мин' }, { id: '60', label: '1 час' }]} />
          <Select style={{ width: 240 }} value={dir} onChange={setDir} options={[{ id: '', label: 'Все направления' }, ...directions.filter((d) => d.enabled).map((d) => ({ id: d.id, label: d.name }))]} />
          <button className="btn" onClick={() => setOwn(true)}><Plus size={15} />Своя история</button>
          <button className="btn primary" disabled={picking} onClick={autoPick}>{picking ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />}Подобрать</button>
          <div className="right"><div className="search" style={{ width: 240 }}><Search size={15} /><input placeholder="Поиск" value={q} onChange={(e) => setQ(e.target.value)} /></div></div>
        </div>
        <div className="row" style={{ gap: 10, margin: '4px 0 14px' }}>
          <b className="sm">{sel.length ? `${sel.length === 1 ? 'Одна история' : `Сборник из ${sel.length} историй`} · ≈ ${minutes} мин` : 'Ничего не выбрано'}</b>
          {sel.length > 0 && <Tag tone={minutes >= range[0] * 0.8 && minutes <= range[1] * 1.25 ? 'green' : 'amber'}>{minutes < range[0] * 0.8 ? 'короче выбранной длительности' : minutes > range[1] * 1.25 ? 'длиннее выбранной' : 'подходит по длительности'}</Tag>}
          {sel.length > 0 && <button className="btn ghost small" onClick={() => setSel([])}>Сбросить</button>}
        </div>
        {!pool.length && !chosen.length && <div className="panel" style={{ display: 'grid', placeItems: 'center', minHeight: 260, borderStyle: 'dashed' }}>
          <button className="btn primary tile-btn" onClick={() => { go('stories'); setSearch(true); }}><Radar size={26} />Поиск историй</button></div>}
        <div className="grid g3">
          {[...chosen, ...pool.filter((x) => !sel.includes(x.id))].map((x) => <StoryCard key={x.id} s={x} on={sel.includes(x.id)} onClick={() => toggle(x.id)} />)}
        </div>
      </>}

      {n === 1 && <div style={{ display: 'grid', gridTemplateRows: 'auto minmax(0,1fr)', gap: 16, height: 'calc(100vh / var(--z, 1) - 252px)', minHeight: 520 }}>
        <Panel title="Стиль картинки" meta={style === 'auto' ? 'подберётся по направлению истории' : styles.data?.find((p) => p.id === style)?.name}>
          <div className="grid" style={{ gridTemplateColumns: `repeat(${(styles.data?.length ?? 6) + 1}, minmax(0,1fr))`, gap: 12 }}>
            <div className={`tile ${style === 'auto' ? 'on' : ''}`} onClick={() => setStyle('auto')} style={{ padding: 8, gap: 8 }}>
              <div className="shot" style={{ aspectRatio: '16/9', display: 'grid', placeItems: 'center', background: 'var(--grad)' }}><Sparkles size={24} color="#fff" /></div>
              <span className="sm b ell">Авто — по истории</span>
            </div>
            {styles.data?.map((p) => (
              <div key={p.id} className={`tile ${style === p.id ? 'on' : ''}`} onClick={() => setStyle(p.id)} style={{ padding: 8, gap: 8 }}>
                <div className="shot" style={{ aspectRatio: '16/9', ...(p.image ? { backgroundImage: `url("${fileUrl(p.image)}")`, backgroundSize: 'cover', backgroundPosition: 'center' } : {}) }} />
                <span className="sm b ell">{p.name}</span>
              </div>
            ))}
          </div>
        </Panel>
        <div className="grid" style={{ gridTemplateColumns: 'repeat(3, minmax(0,1fr))', gap: 16, minHeight: 0 }}>
          <Panel title="Язык и голос" right={<Select style={{ width: 150 }} value={lang} onChange={(v) => { setLang(v); setPicked(''); }} options={langs} />}
            footer={<button className="btn block" onClick={() => setAddVoice(true)}><Plus size={15} />Добавить голос · {langLabel}</button>}>
            <div className="full-seg seg-even" style={{ marginBottom: 10 }}><Seg value={sex} onChange={setSex} options={[{ id: '', label: 'Любой пол' }, { id: 'male', label: 'Мужские' }, { id: 'female', label: 'Женские' }]} /></div>
            {voices.error ? <div className="sm" style={{ color: 'var(--red)' }}>{voices.error}</div>
              : voices.data && !voices.data.items.length ? <div className="col muted sm" style={{ alignItems: 'center', gap: 12, padding: '36px 0' }}><Mic size={22} />Голосов на этом языке пока нет</div>
              : <div className="col" style={{ gap: 4 }}>{voices.data?.items.filter((v) => !sex || v.gender === sex).map((v) => (
                <div key={v.id} className={`list-item ${voice === v.id ? 'on' : ''}`} onClick={() => setPicked(v.id)} style={{ padding: '8px 10px' }}>
                  <button className="btn icon" style={{ borderRadius: '50%', flexShrink: 0, width: 34, height: 34 }} disabled={!v.preview}
                    onClick={(e) => { e.stopPropagation(); if (v.preview) player.toggle(v.id, v.preview); }}>{player.on === v.id ? <Square size={12} /> : <Play size={13} />}</button>
                  <div className="grow" style={{ minWidth: 0 }}><div className="sm b ell row" style={{ gap: 6 }}>{v.favorite && <Star size={12} fill="#ffd84a" color="#ffd84a" style={{ flexShrink: 0 }} />}{v.name.split(' - ')[0]}</div>
                    <div className="xs muted ell">{v.name.split(' - ').slice(1).join(' - ') || v.model}</div></div>
                  {voice === v.id && <Check size={16} color="var(--accent-text)" />}
                </div>))}</div>}
          </Panel>
          <Panel title="Ведущий">
            <div className="col" style={{ gap: 14, height: '100%' }}>
              <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 10, flex: 1, minHeight: 0, overflow: 'auto', alignContent: 'start', paddingRight: 2 }}>
                {[{ id: 'none', name: 'Без ведущего', portrait: null as string | null }, ...(hosts.data ?? [])].map((a) => (
                  <div key={a.id} className={`tile ${avatar === a.id ? 'on' : ''}`} onClick={() => setAvatar(a.id)} style={{ padding: 8, gap: 8 }}>
                    {a.portrait ? <div className="shot" style={{ aspectRatio: '16/9', backgroundImage: `url("${fileUrl(a.portrait)}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} />
                      : <div className="shot" style={{ aspectRatio: '16/9', display: 'grid', placeItems: 'center' }}><span className="xs muted">только сцены</span></div>}
                    <span className="sm b ell">{a.name}</span>
                  </div>
                ))}
              </div>
              <div className="col" style={{ gap: 6 }}><span className="xs muted">Формат ролика</span>
                <div className="full-seg"><Seg value={aspect} onChange={setAspect} options={[{ id: '16:9', label: 'Горизонтальный 16:9' }, { id: '9:16', label: 'Вертикальный 9:16' }]} /></div></div>
              <div className="col" style={{ gap: 6 }}><span className="xs muted">Канал в приветствии</span>
                <input className="input" value={channel} maxLength={60} placeholder="Название канала" onChange={(e) => setChannel(e.target.value)} /></div>
            </div>
          </Panel>
          <Panel title="Фон" right={<div className="full-seg seg-even" style={{ width: 250, opacity: camOff ? 0.4 : 1, pointerEvents: camOff ? 'none' : undefined }}>
            <Seg value={camera} onChange={setCamera} options={[{ id: 'parallax', label: 'Параллакс 2.5D' }, { id: 'zoom', label: 'Наезд' }]} /></div>}>
            <div className="col" style={{ gap: 14, height: '100%' }}>
              <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 10, alignContent: 'start' }}>
                {BG.map(([id, t, d]) => id === 'video'
                  ? <div key={id} className={`tile ${bg === id ? 'on' : ''}`} onClick={() => { setBg('video'); if (!bgFile) pickVideo(); }} style={{ padding: 8, gap: 8 }}>
                      {bgFile?.thumb
                        ? <div className="shot" style={{ aspectRatio: '16/9', backgroundImage: `url("${fileUrl(bgFile.thumb)}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} />
                        : <div className="shot" style={{ aspectRatio: '16/9', display: 'grid', placeItems: 'center', border: '1px dashed var(--line-2, rgba(255,255,255,.14))' }}>
                            <div className="col" style={{ alignItems: 'center', gap: 6 }}><Upload size={22} className="muted" /><span className="xs muted">Выбрать файл</span></div></div>}
                      <div className="col" style={{ gap: 1, minWidth: 0 }}><span className="sm b ell">{t}</span>
                        <span className="xs muted ell">{bgFile ? `${bgFile.name} · ${Math.round(bgFile.seconds)} с` : d}</span></div>
                    </div>
                  : <PreviewTile key={id} on={bg === id} onClick={() => setBg(id)} title={t} sub={id === 'mixed' || id === 'loops' ? `${bgLoops} × ≈${loopCost} кредитов` : d}
                      src={id === 'images' ? (camera === 'zoom' ? prev.data?.bg_images_zoom : prev.data?.bg_images)
                        : id === 'mixed' ? (camera === 'zoom' ? prev.data?.bg_mixed_zoom : prev.data?.bg_mixed) : prev.data?.bg_loop}
                      poster={prev.data?.poster} empty={id === 'loops' && !prev.data?.bg_loop ? 'пример — после первой петли' : undefined} />)}
              </div>
              {(bg === 'mixed' || bg === 'loops') && <div className="col" style={{ gap: 6 }}><span className="xs muted">Сколько видео-петель</span>
                <div className="full-seg"><Seg value={String(bgLoops)} onChange={(v) => setBgLoops(+v)} options={['1', '2', '3', '4', '5'].map((x) => ({ id: x, label: x }))} /></div></div>}
              {bg === 'video' && bgFile && <button className="btn" style={{ alignSelf: 'flex-start' }} onClick={pickVideo}><Upload size={15} />Другой файл</button>}
            </div>
          </Panel>
        </div>
      </div>}

      {n === 2 && s && <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1.35fr) minmax(0,1fr)', gap: 16, height: 'calc(100vh / var(--z, 1) - 252px)', minHeight: 520 }}>
        <Panel title={chosen.length > 1 ? `Сборник из ${chosen.length} историй` : 'История'} meta={`${fmt(chosen.reduce((w, x) => w + x.words, 0))} слов · ≈ ${minutes} мин`}>
          <div className="col" style={{ gap: 16, height: '100%' }}>
            <div className="col" style={{ gap: 14, maxHeight: '40%', overflow: 'auto', flexShrink: 0 }}>
              {chosen.map((x) => (
                <div key={x.id} className="col" style={{ gap: 6 }}>
                  <div style={{ fontSize: 17, fontWeight: 700, lineHeight: 1.3 }}>{x.title}</div>
                  {x.titleEn && x.titleEn !== x.title && <div className="xs muted">{x.titleEn}</div>}
                  {x.summary && <div className="sm" style={{ lineHeight: 1.6, color: 'var(--text-2, #c9cbd6)' }}>{x.summary}</div>}
                </div>
              ))}
            </div>
            <div className="col" style={{ gap: 6, flexShrink: 0 }}>
              <span className="label">Адаптация сюжета</span>
              <textarea className="input" rows={3} value={adapt} maxLength={2000} onChange={(e) => setAdapt(e.target.value)} style={{ resize: 'none', lineHeight: 1.5 }} />
            </div>
            <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gridAutoRows: 'minmax(0,1fr)', gap: 12, flex: 1, minHeight: 0 }}>
              {[
                { t: 'Стиль', v: style === 'auto' ? 'Авто — по истории' : styles.data?.find((p) => p.id === style)?.name ?? '', node: style === 'auto'
                  ? <div className="shot" style={{ flex: 1, minHeight: 0, display: 'grid', placeItems: 'center', background: 'var(--grad)' }}><Sparkles size={34} color="#fff" /></div>
                  : <div className="shot" style={{ flex: 1, minHeight: 0, backgroundImage: `url("${fileUrl(styles.data?.find((p) => p.id === style)?.image ?? '')}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} /> },
                { t: 'Ведущий', v: avatar === 'none' ? 'Без ведущего' : hosts.data?.find((a) => a.id === avatar)?.name ?? '', node: hosts.data?.find((a) => a.id === avatar)?.portrait
                  ? <div className="shot" style={{ flex: 1, minHeight: 0, backgroundImage: `url("${fileUrl(hosts.data?.find((a) => a.id === avatar)?.portrait ?? '')}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} />
                  : <div className="shot" style={{ flex: 1, minHeight: 0, display: 'grid', placeItems: 'center' }}><span className="sm muted">только сцены</span></div> },
                { t: 'Язык и голос', v: `${langLabel} · ${voices.data?.items.find((v) => v.id === voice)?.name.split(' - ')[0] ?? '—'}`, node:
                  <div className="shot" style={{ flex: 1, minHeight: 0, display: 'grid', placeItems: 'center', background: 'linear-gradient(135deg, rgba(62,214,240,.35), rgba(139,108,255,.35))' }}>
                    <div className="col" style={{ alignItems: 'center', gap: 10 }}><Mic size={34} color="#fff" /><div className="row" style={{ gap: 3, alignItems: 'flex-end', height: 22 }}>
                      {[8, 16, 11, 20, 13, 18, 9, 15, 7].map((h, i) => <i key={i} style={{ width: 4, height: h, borderRadius: 2, background: 'rgba(255,255,255,.75)' }} />)}</div></div></div> },
                { t: 'Фон', v: `${BG.find(([id]) => id === bg)?.[1] ?? ''}${camOff ? '' : ` · ${camera === 'parallax' ? 'параллакс' : 'наезд'}`}`, node:
                  bg === 'video' && bgFile?.thumb
                    ? <div className="shot" style={{ flex: 1, minHeight: 0, backgroundImage: `url("${fileUrl(bgFile.thumb)}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} />
                    : <PreviewTile fill src={bg === 'video' ? null : bg === 'loops' ? prev.data?.bg_loop : camera === 'zoom' ? prev.data?.bg_images_zoom : prev.data?.bg_images} poster={prev.data?.poster}
                        empty={bg === 'video' ? 'свой видеофайл' : bg === 'loops' && !prev.data?.bg_loop ? 'пример — после первой петли' : undefined} /> },
              ].map((c) => (
                <div key={c.t} className="tile" style={{ padding: 8, gap: 8, cursor: 'default', minHeight: 0 }}>
                  {c.node}
                  <div className="col" style={{ gap: 1 }}><span className="xs muted">{c.t}</span><span className="sm b ell">{c.v}</span></div>
                </div>
              ))}
            </div>
          </div>
        </Panel>
        <Panel title="Что будет сделано" footer={<div className="col" style={{ width: '100%', gap: 10 }}>
          <div className="row sm"><span className="grow">Проверить сценарий</span><Toggle on={reviewScript} onChange={setReviewScript} /></div>
          <div className="row sm"><span className="grow">Проверить перед монтажом</span><Toggle on={reviewExport} onChange={setReviewExport} /></div></div>}>
          <div className="col" style={{ gap: 0, height: '100%' }}>
            {[
              ['Сценарий', `Claude пересказывает · ${langLabel} · ≈ ${fmt(Math.round(minutes * 130))} слов`],
              ['Озвучка', `Lumean · ${voices.data?.items.find((v) => v.id === voice)?.name.split(' - ')[0] ?? ''} · ≈ ${(minutes * 0.05).toFixed(1).replace('.', ',')} LUMC`],
              ['Персонажи и сцены', 'Claude продумывает героев и сцены по сценарию'],
              ...(bg !== 'video' ? [['Картинки', `≈ ${Math.round(minutes * 60 / 18)} шт. · Flow · бесплатно · недорисованные заказываются снова`]] : []),
              ...(bg === 'mixed' || bg === 'loops' ? [['Видео-петли фона', `${bgLoops} шт. · ≈ ${bgLoops * loopCost} кредитов Flow${bg === 'loops' ? ' · весь фон — петли' : ''}`]] : []),
              ['Упаковка', `${langLabel} · 3 обложки Flow в разных стилях · 3 названия · описание с тайм-кодами · теги`],
              ['Монтаж', `${avatar === 'none' ? 'без ведущего' : 'ведущий в кружке'}${camOff ? '' : ` · ${camera === 'parallax' ? 'параллакс 2.5D' : 'наезд'}`} · субтитры · ${aspect}`],
            ].map(([t, d], i) => (
              <div key={t} className="row" style={{ gap: 14, padding: '12px 4px', borderBottom: '1px solid var(--line)', alignItems: 'center', flex: '1 1 0', minHeight: 0 }}>
                <span className="score s" style={{ background: 'rgba(139,108,255,.16)', color: 'var(--accent-text)', flexShrink: 0 }}>{i + 1}</span>
                <div className="col" style={{ gap: 2, minWidth: 0 }}><span className="sm b">{t}</span><span className="xs muted">{d}</span></div>
              </div>
            ))}
          </div>
        </Panel>
      </div>}

      {addVoice && <VoiceModal language={lang} onClose={() => { setAddVoice(false); voices.reload(); }} onAdded={() => voices.reload()} />}
      <div className="wizard-foot">
        <button className="btn" onClick={() => (n === 0 ? back() : setN(n - 1))}><ArrowLeft size={16} />{n === 0 ? 'Отмена' : 'Назад'}</button>
        <span className="grow sm muted ell">{n < 2 && s ? (sel.length > 1 ? `Сборник из ${sel.length} историй · ≈ ${minutes} мин` : s.title) : ''}</span>
        {n < 2
          ? <button className="btn primary" disabled={!story} style={{ opacity: story ? 1 : 0.5 }} onClick={() => setN(n + 1)}>Далее <ArrowRight size={16} /></button>
          : <button className="btn primary" disabled={busy || !voice || (bg === 'video' && !bgFile)} onClick={async () => {
              setBusy(true);
              try {
                const p = await api<{ id: string }>('/api/projects', { method: 'POST', json: { storyIds: sel, voice, style, avatar, length: len, channel, aspect, reviewScript, reviewExport, camera, background: bg, bgLoops, bgFile: bgFile?.path ?? '', language: lang, adapt } });
                await Promise.all([reloadProjects(), reloadStories()]);
                toast(reviewScript ? 'Запущено: Claude пишет сценарий, потом — ваша проверка' : reviewExport ? 'Запущено: дальше само до монтажа — там ваша проверка' : 'Запущено: дальше всё само — до готового ролика');
                openProject(p.id);
              } catch (e) { toast((e as Error).message); setBusy(false); }
            }}><Rocket size={16} />{voice ? 'Старт' : 'Нужен голос диктора'}</button>}
      </div>
    </div>
  );
}
