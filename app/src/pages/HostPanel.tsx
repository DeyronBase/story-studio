import { useState } from 'react';
import { Wand2, RefreshCw, Film, Loader2, AlertTriangle } from 'lucide-react';
import { api, fileUrl } from '../api/client';
import type { Host } from '../api/types';
import { HOST_GEN, HostGenFields, hostClipCost } from './hostGen';
import { ClickVideo, Tag, ask as askUser, toast } from '../components/ui';
import DetailWindow from '../components/DetailWindow';
import { Zoomable } from '../components/Zoom';

type Stage = 'reading' | 'greeting' | 'loop' | 'farewell' | 'all';
const DONE: Record<Stage, string> = { reading: 'Flow рисует позу «читает»', all: 'Flow делает три видео', greeting: 'Flow делает видео приветствия', loop: 'Flow делает петлю «читает»', farewell: 'Flow делает видео прощания' };

function Media({ label, rel, video, loop, stale, match }: { label: string; rel: string | null; video?: boolean; loop?: boolean; stale?: boolean; match?: number | null }) {
  const src = fileUrl(rel);
  return (
    <div className="col" style={{ gap: 8, minWidth: 0 }}>
      <div className="row" style={{ gap: 8 }}><span className="label grow" style={{ margin: 0 }}>{label}</span>
        {stale && <Tag tone="amber"><AlertTriangle size={11} />со старым портретом</Tag>}
        {match != null && <Tag tone={match >= 90 ? 'green' : 'amber'}>совпадение с портретом {match}%</Tag>}</div>
      {!src ? <div className="shot muted sm" style={{ aspectRatio: '16/9', display: 'grid', placeItems: 'center' }}>ещё нет</div>
        : <Zoomable src={src} video={video} loop={loop}>{video
          ? <ClickVideo src={src} loop={loop} style={{ width: '100%', aspectRatio: '16/9', borderRadius: 14, background: '#000', display: 'block' }} />
          : <img src={src} alt={label} style={{ width: '100%', aspectRatio: '16/9', objectFit: 'cover', borderRadius: 14, display: 'block' }} />}</Zoomable>}
    </div>
  );
}

/** Окно ведущего: портрет и три видео с него (приветствие, петля, прощание);
 *  у каждого — своя кнопка «сделать / переделать». Правка внешности меняет портрет, от него — всё остальное. */
export default function HostPanel({ h, onClose, onChanged }: { h: Host; onClose: () => void; onChanged: () => void }) {
  const [ask, setAsk] = useState('');
  const busy = h.status === 'drawing';
  const [gen, setGen] = useState(h.gen ?? HOST_GEN);
  const cost = hostClipCost(gen);
  const saveGen = (g: typeof gen) => {
    const prev = gen;
    setGen(g);
    api(`/api/hosts/${h.id}`, { method: 'PATCH', json: { gen: g } }).catch((e) => { toast((e as Error).message); setGen(prev); onChanged(); });
  };
  const stale = (k: string) => h.stale?.includes(k);

  const call = async (path: string, json: unknown, ok: string) => {
    try { await api(path, { method: path.endsWith(h.id) ? 'PATCH' : 'POST', json }); toast(ok); onChanged(); } catch (e) { toast((e as Error).message); }
  };
  const make = async (stage: Stage) => {
    if (stage !== 'reading' && !await askUser(`${stage === 'all' ? 'Три видео' : 'Видео'} тратит кредиты Flow: ${cost}${stage === 'all' ? ' за каждое' : ''}. Заказать?`, { ok: 'Заказать' })) return;
    call(`/api/hosts/${h.id}/make`, { stage }, DONE[stage]);
  };

  return (
    <DetailWindow onClose={onClose}
      title={<input className="input" style={{ maxWidth: 420, fontWeight: 700, fontSize: 16 }} defaultValue={h.name} maxLength={40}
        onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== h.name && call(`/api/hosts/${h.id}`, { name: e.target.value.trim() }, 'Имя сохранено')} />}
      media={<div className="col" style={{ gap: 20 }}>
        <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 18 }}>
          <Media label="Портрет" rel={h.portrait} />
          <Media label="Поза «читает»" rel={h.reading} match={h.readingMatch} />
        </div>
        <div className="grid" style={{ gridTemplateColumns: '1fr 1fr 1fr', gap: 18 }}>
          <Media label="Приветствие" rel={h.greeting} video stale={stale('greeting')} />
          <Media label="Петля «читает»" rel={h.loop} video loop stale={stale('loop')} />
          <Media label="Прощание" rel={h.farewell} video stale={stale('farewell')} />
        </div>
      </div>}
      side={<>
        {busy && <div className="row sm muted" style={{ gap: 8 }}><Loader2 size={15} className="spin" />{h.note}</div>}
        <div className="field" style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}><span>Изменить внешность</span>
          <textarea className="textarea" rows={3} style={{ flex: 1, resize: 'none' }} value={ask} onChange={(e) => setAsk(e.target.value)} placeholder="Свитер синий, свет за спиной теплее" /></div>
        <button className="btn primary" disabled={busy || ask.trim().length < 3}
          onClick={() => { call(`/api/hosts/${h.id}/edit`, { instruction: ask }, 'Flow перерисовывает портрет'); setAsk(''); }}>
          <Wand2 size={15} />Перерисовать портрет</button>
        <div className="col" style={{ gap: 8, marginTop: 6 }}>
          <span className="label" style={{ margin: 0 }}>Генерация</span>
          <HostGenFields g={gen} onChange={saveGen} />
        </div>
        <div className="col" style={{ gap: 8, marginTop: 6 }}>
          <span className="label" style={{ margin: 0 }}>Переделать</span>
          <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            <button className="btn" disabled={busy || !h.portrait} onClick={() => make('reading')}><RefreshCw size={15} />Поза</button>
            <button className="btn" disabled={busy || !h.reading} onClick={() => make('greeting')}><Film size={15} />Приветствие</button>
            <button className="btn" disabled={busy || !h.reading} onClick={() => make('loop')}><Film size={15} />Петля</button>
            <button className="btn" disabled={busy || !h.reading} onClick={() => make('farewell')}><Film size={15} />Прощание</button>
            <button className="btn" style={{ gridColumn: '1 / -1' }} disabled={busy || !h.reading} onClick={() => make('all')}><Film size={15} />Все три видео</button>
          </div>
          {cost && <span className="xs muted">{cost}</span>}
        </div>
      </>}
    />
  );
}
