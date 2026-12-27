import { useEffect, useState } from 'react';
import { CheckCircle2, AlertTriangle, RotateCcw, ArrowRight, Wand2, Loader2 } from 'lucide-react';
import { useApp } from '../../context';
import { api } from '../../api/client';
import { Panel, Tag, dur, toast } from '../../components/ui';
import { isBusy } from '../../data/projects';

const color: Record<string, string> = { hook: '#ff5ca8', intro: '#a78bfa', setup: '#60a5fa', rising: 'var(--amber)', twist: '#ff6b7a', climax: '#fb923c', resolution: 'var(--green)', outro: 'var(--cyan)' };

interface Section { id: string; kind: string; title: string; text: string; words: number; flags: string[] }
interface Script {
  version: number; sections: Section[]; words: number; seconds: number;
  checks: { ok: boolean; text: string; section: string | null }[] | null;
  versions: { n: number; author: string; note: string; words: number; at: number }[];
}

const time = (ts: number) => new Date(ts * 1000).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });

export default function ScriptStep({ pid }: { pid: string }) {
  const { setStep, projects, reloadProjects } = useApp();
  const p = projects.find((x) => x.id === pid);
  const [sc, setSc] = useState<Script | null>(null);
  const [ask, setAsk] = useState('');
  const busy = isBusy(p);
  // «Утвердить» — только пока сценарий не утверждён: дальше этапы уже пошли, повторное нажатие запустило бы их снова
  const vs = p?.stages?.find((x) => x.id === 'voice');
  const needApprove = !!p && p.step < 1 && (vs ? vs.state === 'todo' : true) && (p.status === 'review' || p.status === 'waiting');

  const load = () => api<Script | null>(`/api/projects/${pid}/script`).then(setSc).catch((e) => toast(e.message));
  // перечитываем сценарий, когда меняется состояние проекта (агент закончил шаг)
  useEffect(() => { load(); }, [pid, p?.status, p?.note]); // eslint-disable-line react-hooks/exhaustive-deps

  const saveSection = async (id: string, text: string) => {
    if (!sc) return;
    const cur = sc.sections.find((s) => s.id === id);
    if (!cur || cur.text.trim() === text.trim()) return;
    const sections = sc.sections.map((s) => ({ kind: s.kind, title: s.title, text: s.id === id ? text : s.text }));
    try { setSc(await api<Script>(`/api/projects/${pid}/script`, { method: 'PUT', json: { sections } })); reloadProjects(); }
    catch (e) { toast((e as Error).message); }
  };
  const rewrite = async () => {
    try { await api(`/api/projects/${pid}/script/edit`, { method: 'POST', json: { instruction: ask } }); setAsk(''); toast('Claude переписывает сценарий'); reloadProjects(); }
    catch (e) { toast((e as Error).message); }
  };
  const revert = async (n: number) => {
    try { setSc(await api<Script>(`/api/projects/${pid}/script/revert`, { method: 'POST', json: { n } })); toast(`Возвращена версия v${n}`); reloadProjects(); }
    catch (e) { toast((e as Error).message); }
  };
  const approve = async () => {
    try { await api(`/api/projects/${pid}/script/approve`, { method: 'POST' }); await reloadProjects(); setStep('voice'); }
    catch (e) { toast((e as Error).message); }
  };
  const retry = async () => {
    try { await api(`/api/projects/${pid}/retry`, { method: 'POST' }); reloadProjects(); } catch (e) { toast((e as Error).message); }
  };

  if (!sc) {
    return (
      <Panel className="glow" title="Сценарий">
        <div style={{ display: 'grid', placeItems: 'center', padding: '80px 0' }}>
          <div className="col" style={{ alignItems: 'center', gap: 14 }}>
            {p?.status === 'failed'
              ? <><AlertTriangle size={28} color="var(--red)" /><div className="b">{p.note}</div><button className="btn primary" onClick={retry}><RotateCcw size={15} />Повторить</button></>
              : <><Loader2 size={28} className="spin" color="var(--accent-text)" /><div className="b">{p?.note || 'Готовлю сценарий'}</div></>}
          </div>
        </div>
      </Panel>
    );
  }

  return (
    <div className="layout" style={{ gridTemplateColumns: 'minmax(0,1fr) 340px' }}>
      <Panel className="glow" title="Сценарий" meta={`${sc.words.toLocaleString('ru')} слов · ≈ ${dur(sc.seconds)} · версия v${sc.version}`}
        footer={<>
          {busy ? <span className="row sm muted" style={{ gap: 8 }}><Loader2 size={15} className="spin" />{p?.note}</span> : null}
          {p?.status === 'failed' && <span className="row sm" style={{ gap: 8, color: 'var(--red)' }}><AlertTriangle size={15} />{p.note}<button className="btn" onClick={retry}><RotateCcw size={14} />Повторить</button></span>}
          <span className="grow" />
          {needApprove ? <button className="btn primary" disabled={busy} onClick={approve}>Утвердить сценарий <ArrowRight size={15} /></button>
            : <button className="btn primary" onClick={() => setStep('voice')}>К озвучке <ArrowRight size={15} /></button>}</>}>
        <div className="doc">
          {sc.sections.map((s) => (
            <section key={`${sc.version}-${s.id}`}>
              <div className="doc-h"><i style={{ background: color[s.kind], boxShadow: `0 0 8px ${color[s.kind]}` }} />{s.title}<span>{s.words} слов</span></div>
              {s.flags.map((f) => <div key={f} className="doc-flag"><AlertTriangle size={14} />{f}</div>)}
              <div className="doc-t" contentEditable={!busy} suppressContentEditableWarning spellCheck={false} style={{ whiteSpace: 'pre-wrap' }}
                onBlur={(e) => saveSection(s.id, e.currentTarget.innerText)}>{s.text}</div>
            </section>
          ))}
        </div>
      </Panel>

      <Panel title="Проверка и правки">
        <div className="col" style={{ gap: 11 }}>
          {sc.checks
            ? [...sc.checks].sort((a, b) => Number(a.ok) - Number(b.ok)).map((c, i) => <div key={i} className={`row sm ${c.ok ? 'dim' : ''}`} style={{ alignItems: 'flex-start' }}>{c.ok ? <CheckCircle2 size={16} color="var(--green)" style={{ flexShrink: 0 }} /> : <AlertTriangle size={16} color="var(--amber)" style={{ flexShrink: 0 }} />}{c.text}</div>)
            : <div className="row sm muted" style={{ gap: 8 }}>{busy ? <><Loader2 size={15} className="spin" />Проверка идёт</> : 'Эта версия не проверялась'}</div>}
        </div>

        <div className="sep" style={{ margin: '20px 0' }} />
        <span className="label">Правка через Claude</span>
        <textarea className="textarea" rows={3} value={ask} onChange={(e) => setAsk(e.target.value)} placeholder="Например: сделай вступление короче и напряжённее" />
        <button className="btn block" style={{ marginTop: 8 }} disabled={!ask.trim() || busy} onClick={rewrite}><Wand2 size={15} />Переписать</button>

        <div className="sep" style={{ margin: '20px 0' }} />
        <span className="label">Версии</span>
        <div className="col" style={{ gap: 2 }}>
          {sc.versions.map((v, i) => (
            <div key={v.n} className={`list-item ${i === 0 ? 'on' : ''}`} style={{ padding: '8px 10px' }}>
              <Tag tone={i === 0 ? 'violet' : ''}>v{v.n}</Tag>
              <div className="grow" style={{ minWidth: 0 }}><div className="sm ell">{v.note.replace(/ · \d\d:\d\d:\d\d$/, '')}</div><div className="xs muted">{v.author === 'user' ? 'Вы' : 'Claude'} · {time(v.at)}</div></div>
              {i > 0 && <button className="btn ghost icon" title="Вернуть эту версию" disabled={busy} onClick={() => revert(v.n)}><RotateCcw size={14} /></button>}
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}
