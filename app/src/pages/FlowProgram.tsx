import { useEffect, useState } from 'react';
import { Wrench, RefreshCw, Loader2, Undo2, Download, X } from 'lucide-react';
import { api } from '../api/client';
import { useApi } from '../api/hooks';
import { Modal, Tag, ask, toast } from '../components/ui';

interface Program {
  upstream?: string; date?: string; own: boolean; kind?: 'fix' | 'update' | null; at?: number | null; note?: string | null; stage: string | null;
  log: { t: number; text: string }[]; check: { at: number; count: number; date: string | null; titles: string[] } | null;
  job: { id: number; status: string; error: string | null } | null;
}
const day = (iso?: string | null) => (iso ? iso.split('-').reverse().join('.') : '—');
const dayOf = (t?: number | null) => (t ? new Date(t * 1000).toLocaleDateString('ru-RU') : '');

/** Программа Flow (flow-mcp): обновить до свежей версии автора или починить с Claude, когда Google изменил интерфейс Flow. */
export default function FlowProgram() {
  const { data: p, setData, reload } = useApi<Program>('/api/flow/program');
  const [win, setWin] = useState<'fix' | 'update' | null>(null);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const run = p?.job?.status === 'queued' || p?.job?.status === 'running';
  useEffect(() => {
    if (!run) return;
    const t = setInterval(reload, 2000);
    return () => clearInterval(t);
  }, [run, reload]);
  if (!p) return null;

  const act = async (action: 'check' | 'update' | 'fix' | 'reset') => {
    setBusy(true);
    try {
      const r = await api<Program>(`/api/flow/program/${action}`, { method: 'POST', json: { text } });
      setData(r);
      if (action === 'check') { if (r.check?.count) setWin('update'); else toast('Обновлений нет'); }
      if (action === 'fix') setText('');
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const cancel = async () => {
    try { await api(`/api/jobs/${p.job!.id}/cancel`, { method: 'POST' }); reload(); } catch (e) { toast((e as Error).message); }
  };
  const failed = p.job?.status === 'failed' ? p.job.error : null;
  const last = p.log[p.log.length - 1]?.text;
  const line = run ? (p.stage ?? 'Ждёт очереди') : failed ?? (p.job?.status === 'done' && last ? last : null);

  return <>
    <div className="card" style={{ padding: '14px 20px', cursor: 'default' }}>
      <div className="row" style={{ gap: 14, minHeight: 40 }}>
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="row" style={{ gap: 10 }}><b>Программа Flow</b>
            {p.own ? <Tag tone="violet">{p.kind === 'fix' ? `Починена ${dayOf(p.at)}` : `Обновлена ${dayOf(p.at)}`}</Tag> : <Tag>{`Версия ${day(p.date)}`}</Tag>}</div>
          {line && <div className="xs muted ell" title={line} style={{ marginTop: 4, color: failed && !run ? 'var(--red)' : undefined }}>{line}</div>}
        </div>
        {run ? <><Loader2 size={16} className="spin" /><button className="btn" onClick={() => setWin('fix')}>Подробнее</button></> : <>
          {p.own && <button className="btn ghost" disabled={busy} onClick={async () => { if (await ask('Вернуть версию Flow из установщика?', { ok: 'Вернуть' })) act('reset'); }}><Undo2 size={14} />Вернуть исходную</button>}
          <button className="btn" disabled={busy} onClick={() => (p.check?.count ? setWin('update') : act('check'))}>
            {busy ? <Loader2 size={14} className="spin" /> : p.check?.count ? <Download size={14} /> : <RefreshCw size={14} />}{p.check?.count ? 'Обновить' : 'Проверить обновления'}</button>
          <button className="btn primary" disabled={busy} onClick={() => setWin('fix')}><Wrench size={14} />Починить</button></>}
      </div>
    </div>
    {win && <Modal icon={win === 'fix' ? <Wrench size={18} color="#fff" /> : <Download size={18} color="#fff" />} title={win === 'fix' ? 'Починить Flow' : 'Обновить Flow'} width={960} onClose={() => setWin(null)} footer={<>
      <span className="grow" />
      {run ? <button className="btn" onClick={cancel}><X size={14} />Остановить</button> : <button className="btn" onClick={() => setWin(null)}>Закрыть</button>}
      <button className="btn primary" disabled={busy || run || (win === 'update' && !p.check?.count)} onClick={() => act(win)}>{run ? <Loader2 size={14} className="spin" /> : null}{win === 'fix' ? 'Починить' : 'Обновить'}</button>
    </>}>
      <div style={{ padding: '18px 24px', display: 'flex', flexDirection: 'column', gap: 14 }}>
        {!run && (win === 'fix'
          ? <label className="field"><span>Что не работает</span><textarea className="textarea" rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder="Например: картинки рисуются, но не скачиваются" /></label>
          : p.check && <div className="col" style={{ gap: 6 }}><span className="label">{`Новое до ${day(p.check.date)}`}</span>
            <div data-notr style={{ maxHeight: 320, overflow: 'auto' }}>{p.check.titles.map((t, i) => <div key={i} className="sm" style={{ padding: '6px 0' }}>{t}</div>)}</div></div>)}
        {(run || p.log.length > 0) && <div className="col" style={{ gap: 6 }}><span className="label">Ход работы</span>
          <div style={{ maxHeight: 340, overflow: 'auto', display: 'flex', flexDirection: 'column-reverse' }}>
            {[...p.log].reverse().map((l, i) => <div key={p.log.length - i} className="row sm" style={{ gap: 12, padding: '5px 0', opacity: i ? 0.65 : 1 }}>
              <span className="xs muted" style={{ width: 62 }}>{new Date(l.t * 1000).toLocaleTimeString('ru-RU')}</span><span>{l.text}</span></div>)}
          </div></div>}
        {!run && failed && <div className="sm" style={{ color: 'var(--red)' }}>{failed}</div>}
        {!run && !failed && p.own && p.note && <div className="sm" data-notr>{p.note}</div>}
      </div>
    </Modal>}
  </>;
}
