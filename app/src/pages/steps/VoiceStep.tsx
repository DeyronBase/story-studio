import { useEffect, useRef, useState } from 'react';
import { Play, Square, Mic, Loader2, CheckCircle2, AlertTriangle, ArrowRight, Circle } from 'lucide-react';
import { useApp } from '../../context';
import { api, fileUrl } from '../../api/client';
import { Panel, Tag, dur, toast, usePlayer } from '../../components/ui';
import { isBusy } from '../../data/projects';

interface Part { id: string; title: string; words: number; chars: number; file: string | null; seconds: number | null; stale: boolean; timings: boolean }
interface Voice { sections: Part[]; seconds: number; ready: number; total: number }

/** Шаг «Озвучка»: части сценария, их звук от Lumean, цена до запуска; озвучиваются только новые и изменённые части. */
export default function VoiceStep({ pid }: { pid: string }) {
  const { projects, reloadProjects, setStep } = useApp();
  const p = projects.find((x) => x.id === pid);
  const busy = isBusy(p);
  const [v, setV] = useState<Voice | null>(null);
  const [price, setPrice] = useState<{ lmc: number; chars: number; parts: number } | null>(null);
  const player = usePlayer();
  const vRef = useRef(v);
  vRef.current = v;

  const load = () => api<Voice>(`/api/projects/${pid}/voice`).then(setV).catch((e) => toast(e.message));
  useEffect(() => { load(); }, [pid, p?.status, p?.note]); // eslint-disable-line react-hooks/exhaustive-deps
  const todo = v ? v.total - v.ready : 0;
  useEffect(() => {
    if (!v || !todo || busy) { setPrice(null); return; }
    api<{ lmc: number; chars: number; parts: number }>(`/api/projects/${pid}/voice/price`, { method: 'POST' }).then(setPrice).catch(() => setPrice(null));
  }, [v?.ready, v?.total, busy]); // eslint-disable-line react-hooks/exhaustive-deps

  // дальше — следующая озвученная часть, как в ролике (по свежему списку частей)
  const next = (key: string) => {
    const list = vRef.current?.sections.filter((x) => x.file) ?? [];
    const n = list[list.findIndex((x) => x.id === key) + 1];
    return n?.file ? { key: n.id, url: fileUrl(n.file)! } : null;
  };
  const play = (s: Part) => { if (s.file) player.toggle(s.id, fileUrl(s.file)!, next); };
  const start = async () => {
    try { await api(`/api/projects/${pid}/voice`, { method: 'POST' }); toast('Lumean озвучивает'); reloadProjects(); }
    catch (e) { toast((e as Error).message); }
  };

  if (!v) return null;
  if (!v.total) return <Panel className="glow" title="Озвучка"><div className="col muted sm" style={{ alignItems: 'center', gap: 12, padding: '80px 0' }}><Mic size={26} />Сначала сценарий</div></Panel>;

  return (
    <Panel title="Озвучка" meta={`${v.ready} из ${v.total} частей · ${dur(v.seconds)}`}
      right={todo > 0 ? <button className="btn primary small" disabled={busy} onClick={start}>
        {busy ? <Loader2 size={14} className="spin" /> : <Mic size={14} />}{v.ready ? `Озвучить изменённые (${todo})` : 'Озвучить'}{price ? ` · ${price.lmc.toFixed(2).replace('.', ',')} LUMC` : ''}</button> : undefined}
      footer={<>{busy && <span className="row sm muted" style={{ gap: 8 }}><Loader2 size={15} className="spin" />{p?.note}</span>}<span className="grow" />
        <button className="btn primary" onClick={() => setStep('cast')}>К персонажам <ArrowRight size={15} /></button></>}>
      <div className="col" style={{ gap: 6 }}>
        {v.sections.map((s, i) => (
          <div key={s.id} className="list-item" style={{ gap: 14 }}>
            <button className="btn icon" style={{ borderRadius: '50%', flexShrink: 0 }} disabled={!s.file} onClick={() => play(s)}>{player.on === s.id ? <Square size={13} /> : <Play size={14} />}</button>
            <span className="xs muted" style={{ width: 22 }}>{i + 1}</span>
            <div className="grow" style={{ minWidth: 0 }}><div className="sm b ell">{s.title}</div><div className="xs muted">{s.words} слов</div></div>
            <span className="sm muted" style={{ width: 52, textAlign: 'right' }}>{s.seconds ? dur(s.seconds) : ''}</span>
            <span style={{ width: 150, display: 'flex', justifyContent: 'flex-end' }}>
              {s.stale ? <Tag tone="amber"><AlertTriangle size={11} />текст изменён</Tag>
                : s.file ? <Tag tone="green"><CheckCircle2 size={11} />{s.timings ? 'готово · тайм-коды' : 'готово'}</Tag>
                : <Tag><Circle size={10} />не озвучено</Tag>}
            </span>
          </div>
        ))}
      </div>
    </Panel>
  );
}
