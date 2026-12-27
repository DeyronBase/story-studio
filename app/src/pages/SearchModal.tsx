import type { Settings } from '../api/types';
import { useApi } from '../api/hooks';
import { useEffect, useState, type ReactNode } from 'react';
import { X, Radar, Check, Plus, Cpu, Sparkles, CheckCircle2, Loader2, Ruler, CalendarDays, ThumbsUp, Users, Hash, Languages } from 'lucide-react';
import { useApp } from '../context';
import { api } from '../api/client';
import { Modal, Seg, fmt, toast } from '../components/ui';

type Job = { id: number; status: string; error: string | null; steps: { step_key: string; status: string }[]; funnel: Record<string, number> };
const stages = [
  'Собираю посты из сообществ', 'Отбрасываю короткие и непопулярные', 'Склеиваю оригиналы с обновлениями',
  'С обновлениями автора', 'ИИ оценивает сюжет', 'Подходящих историй',
] as const;
const musts = ['С обновлениями автора', 'Есть развязка', 'Без NSFW', 'Без историй о детях'];
const minWords = { short: 500, mid: 1200, long: 2000 };

function Tile({ icon, title, value, children }: { icon: ReactNode; title: string; value: string; children: ReactNode }) {
  return (
    <div className="ftile">
      <div className="row" style={{ gap: 10 }}>
        <span className="fic">{icon}</span>
        <span className="b sm grow">{title}</span>
        <span className="xs" style={{ color: 'var(--accent-text)' }}>{value}</span>
      </div>
      {children}
    </div>
  );
}

export default function SearchModal() {
  const { setSearch, go, directions, reloadStories } = useApp();
  const [sel, setSel] = useState<string[]>(() => directions.filter((d) => d.enabled).map((d) => d.id));
  const [len, setLen] = useState<'short' | 'mid' | 'long'>('long');
  const [period, setPeriod] = useState<'week' | 'month' | 'year' | 'all'>('month');
  const prefs = useApi<Settings>('/api/settings');
  const [cast, setCast] = useState<'any' | 'few' | 'many'>('any');
  const [limit, setLimit] = useState<'20' | '50' | '100'>('50');
  const [lang, setLang] = useState<'en' | 'any'>('en');
  const [ups, setUps] = useState(1000);
  const [must, setMust] = useState<string[]>(musts.slice(1));
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [extra, setExtra] = useState<string[]>([]);
  const [removed, setRemoved] = useState<string[]>([]);
  const [kw, setKw] = useState('');
  const close = () => setSearch(false);

  // ход поиска — с сервера
  useEffect(() => {
    if (!job || ['done', 'failed', 'cancelled'].includes(job.status)) return;
    // сбой связи не останавливает слежение: новая копия задания — новый опрос через ту же паузу
    const t = setTimeout(() => api<Job>(`/api/scan/${job.id}`).then((j) => { setJob(j); if (j.status === 'done') reloadStories(); }).catch(() => setJob((x) => x && { ...x })), 1200);
    return () => clearTimeout(t);
  }, [job, reloadStories]);
  const start = async () => {
    setBusy(true);
    try {
      const j = await api<Job>('/api/scan', { method: 'POST', json: {
        directions: sel, period, min_words: minWords[len], min_upvotes: ups, limit: +limit, english: lang === 'en',
        no_nsfw: must.includes(musts[2]), require_updates: must.includes(musts[0]), require_resolution: must.includes(musts[1]),
        no_minors: must.includes(musts[3]), cast, keywords: extra.length || removed.length ? words : undefined,
      } });
      setJob({ ...j, funnel: {} });
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const f = job?.funnel ?? {};
  const dirSteps = job?.steps.filter((x) => x.step_key.startsWith('dir:')) ?? [];
  const dirsDone = dirSteps.filter((x) => x.status === 'done').length;
  const finished = job?.status === 'done';
  const failed = job?.status === 'failed';
  const run = !job ? -1 : finished ? stages.length : dirsDone < dirSteps.length ? Math.min(2, dirsDone ? 2 : 0) : 4;
  const good = Math.max(0, (f['историй'] ?? 0) - (f['отклонено'] ?? 0));
  const values = [f['получено'], f['подошло'], f['историй'], f['с обновлениями'], f['оценено'], finished ? good : undefined];

  const chosen = directions.filter((d) => sel.includes(d.id));
  const subs = [...new Set(chosen.flatMap((d) => d.subreddits))];
  const words = [...new Set([...chosen.flatMap((d) => d.keywords), ...extra])].filter((w) => !removed.includes(w));
  const addKw = () => { const w = kw.trim(); if (w) { setExtra([...extra, w]); setRemoved(removed.filter((x) => x !== w)); } setKw(''); };
  const flip = (l: string[], x: string) => (l.includes(x) ? l.filter((y) => y !== x) : [...l, x]);

  return (
    <Modal icon={<Radar size={19} color="#fff" />} glow title="Поиск историй" width={1000} style={{ maxHeight: '100%' }} onClose={close} footer={run < 0 ? <>
      <span className="sm muted grow">{(() => {
        // архив Arctic Shift: по 100 постов за запрос, до 15 запросов на сообщество, пауза ~1 с; Opus оценивает лучших
        const pages = { week: 3, month: 15, year: 15, all: 15 }[period];
        const min = Math.max(1, Math.ceil((subs.length * pages * 1.5 + (prefs.data?.ai_score_top ?? 10) * 25) / 60));
        return `до ${fmt(subs.length * pages * 100)} постов из архива · ≈ ${min} мин · Opus оценит ${prefs.data?.ai_score_top ?? 10} лучших`;
      })()}</span>
      <button className="btn" onClick={close}>Отмена</button>
      <button className="btn primary" disabled={!sel.length || busy} onClick={start}><Radar size={16} />Начать поиск</button>
    </> : <>
      <span className="grow" />
      {failed
        ? <button className="btn" onClick={() => setJob(null)}>Назад</button>
        : !finished
          ? <button className="btn" onClick={() => { close(); toast('Поиск продолжается в фоне'); }}>Свернуть</button>
          : <button className="btn primary" onClick={() => { close(); go('stories'); }}>{good ? `Смотреть новые истории · ${good}` : 'Закрыть'}</button>}
    </>}>

        {run < 0 ? (
          <div style={{ padding: '20px 24px', overflow: 'auto', display: 'flex', flexDirection: 'column', gap: 22 }}>
            <div>
              <span className="label">Что ищем</span>
              <div className="row" style={{ flexWrap: 'wrap', gap: 8 }}>
                {directions.map((d) => {
                  const on = sel.includes(d.id);
                  return (
                    <button key={d.id} className={`chip ${on ? 'on' : ''}`} onClick={() => setSel(flip(sel, d.id))}>
                      {on ? <Check size={14} /> : <i style={{ background: d.color }} />}{d.name}
                    </button>
                  );
                })}
                <button className="chip" style={{ borderStyle: 'dashed' }} onClick={() => { close(); go('settings', 'search'); }}><Plus size={14} />Своё направление</button>
              </div>
              <div className="scope">
                <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
                  <span className="xs muted" style={{ width: 92 }}>Сообщества</span>
                  {subs.length ? subs.map((s) => <span key={s} className="kw" style={{ color: 'var(--accent-text)' }}>r/{s}</span>) : <span className="xs muted">выберите направление</span>}
                </div>
                <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
                  <span className="xs muted" style={{ width: 92 }}>Слова</span>
                  {words.map((w) => <span key={w} className="kw">{w}<X size={11} className="muted" style={{ cursor: 'pointer' }} onClick={() => setRemoved([...removed, w])} /></span>)}
                  <input className="kw-input" placeholder="+ добавить слово" value={kw} onChange={(e) => setKw(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && addKw()} onBlur={addKw} />
                </div>
              </div>
            </div>

            <div>
              <span className="label">Фильтры</span>
              <div className="grid" style={{ gridTemplateColumns: 'repeat(3, minmax(0,1fr))', gap: 12 }}>
                <Tile icon={<Ruler size={15} />} title="Длина" value={len === 'short' ? 'видео до 10 мин' : len === 'mid' ? 'видео 10–18 мин' : 'видео 18–25 мин'}>
                  <Seg value={len} onChange={setLen} options={[{ id: 'short', label: 'Короткие' }, { id: 'mid', label: 'Средние' }, { id: 'long', label: 'Длинные' }]} />
                </Tile>
                <Tile icon={<CalendarDays size={15} />} title="Опубликовано" value={{ week: 'за неделю', month: 'за месяц', year: 'за год', all: 'когда угодно' }[period]}>
                  <Seg value={period} onChange={setPeriod} options={[{ id: 'week', label: 'Неделя' }, { id: 'month', label: 'Месяц' }, { id: 'year', label: 'Год' }, { id: 'all', label: 'Всё' }]} />
                </Tile>
                <Tile icon={<ThumbsUp size={15} />} title="Популярность" value={`от ${fmt(ups)} голосов`}>
                  <div style={{ height: 36, display: 'flex', alignItems: 'center' }}><input type="range" min={100} max={10000} step={100} value={ups} onChange={(e) => setUps(+e.target.value)} style={{ ['--fill' as string]: `${((ups - 100) / 9900) * 100}%` }} /></div>
                </Tile>
                <Tile icon={<Users size={15} />} title="Главные герои" value={{ any: 'сколько угодно', few: '2–3 человека', many: '4 и больше' }[cast]}>
                  <Seg value={cast} onChange={setCast} options={[{ id: 'any', label: 'Любое' }, { id: 'few', label: '2–3' }, { id: 'many', label: '4+' }]} />
                </Tile>
                <Tile icon={<Languages size={15} />} title="Язык оригинала" value={lang === 'en' ? 'английский' : 'любой'}>
                  <Seg value={lang} onChange={setLang} options={[{ id: 'en', label: 'Английский' }, { id: 'any', label: 'Любой' }]} />
                </Tile>
                <Tile icon={<Hash size={15} />} title="Сколько найти" value={`${limit} историй`}>
                  <Seg value={limit} onChange={setLimit} options={[{ id: '20', label: '20' }, { id: '50', label: '50' }, { id: '100', label: '100' }]} />
                </Tile>
              </div>
            </div>

            <div>
              <span className="label">Обязательно</span>
              <div className="row" style={{ flexWrap: 'wrap', gap: 8 }}>
                {musts.map((m) => <button key={m} className={`chip ${must.includes(m) ? 'on' : ''}`} onClick={() => setMust(flip(must, m))}>{must.includes(m) ? <Check size={14} /> : <Plus size={14} />}{m}</button>)}
              </div>
            </div>
          </div>
        ) : (
          <div style={{ padding: '36px 24px', display: 'grid', placeItems: 'center' }}>
            <div style={{ width: 'min(620px, 100%)' }}>
              <div className="b" style={{ fontSize: 17, marginBottom: 4 }}>{failed ? 'Поиск остановлен' : finished ? 'Поиск завершён' : 'Идёт поиск…'}</div>
              <div className="sm muted" style={{ marginBottom: 22 }}>{failed ? <span style={{ color: 'var(--red)' }}>{job?.error}</span> : <>{chosen.map((d) => d.name).join(', ')} · {subs.length} сообществ{!finished && dirSteps.length > 1 ? ` · направление ${Math.min(dirsDone + 1, dirSteps.length)} из ${dirSteps.length}` : ''}</>}</div>
              <div className="col" style={{ gap: 14 }}>
                {stages.map((t, i) => {
                  const v = values[i];
                  const top = Math.max(10, values[0] ?? 0);
                  return (
                    <div key={t} style={{ opacity: i <= run || v ? 1 : 0.35 }}>
                      <div className="row sm" style={{ marginBottom: 6 }}>
                        {i < run || (finished && i === run) ? <CheckCircle2 size={16} color="var(--green)" /> : i === run && !failed ? <Loader2 size={16} className="spin" color="var(--accent-text)" /> : i === 4 ? <Sparkles size={16} className="muted" /> : <Cpu size={16} className="muted" />}
                        <span className="grow">{t}</span><b>{v != null ? fmt(v) : '—'}</b>
                      </div>
                      <div className="bar"><div style={{ width: v ? `${Math.max(4, (Math.log10(v + 1) / Math.log10(top + 1)) * 100)}%` : '0%' }} /></div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}

    </Modal>
  );
}
