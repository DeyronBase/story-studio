import { useState } from 'react';
import { RefreshCw, AlertCircle, CheckCircle2, Loader2, ArrowRight, Images } from 'lucide-react';
import { useApp } from '../../context';
import { api } from '../../api/client';
import { useApi } from '../../api/hooks';
import type { Style } from '../../api/types';
import DetailWindow from '../../components/DetailWindow';
import { Bar, Panel, Portrait, Seg, Tag, hueOf, toast } from '../../components/ui';
import { usePlan, Img, type Plan } from './CastStep';

export default function ScenesStep({ pid }: { pid: string }) {
  const { setStep, reloadProjects } = useApp();
  const { plan, setPlan, project, busy } = usePlan(pid);
  const styles = useApi<Style[]>('/api/resources/styles');
  const [id, setId] = useState<number | null>(null);
  const [f, setF] = useState<'all' | 'todo' | 'failed'>('all');
  if (plan === undefined) return null;
  if (!plan) {
    return <Panel className="glow" title="Сцены"><div className="muted sm" style={{ padding: '70px 0', textAlign: 'center' }}>
      {busy ? <span className="row" style={{ gap: 8, justifyContent: 'center' }}><Loader2 size={15} className="spin" />{project?.note}</span> : 'Сцены появятся после утверждения сценария'}
    </div></Panel>;
  }
  const list = plan.scenes;
  const s = list.find((x) => x.id === id);
  const done = list.filter((x) => x.image).length;
  const shown = list.filter((x) => f === 'all' || (f === 'todo' ? !x.image : x.status === 'failed'));
  const style = styles.data?.find((p) => p.id === plan.style)?.name;
  const portrait = (n: string) => plan.characters.find((c) => c.name === n)?.portrait ?? null;

  const draw = async (ids?: number[]) => {
    try { await api(`/api/projects/${pid}/draw`, { method: 'POST', json: { only: 'scenes', ...(ids ? { ids } : {}) } }); toast('Flow рисует сцены'); reloadProjects(); }
    catch (e) { toast((e as Error).message); }
  };
  const savePrompt = async (value: string) => {
    if (!s || s.prompt === value || value.trim().length < 10) return;
    try { setPlan(await api<Plan>(`/api/projects/${pid}/plan/scenes/${s.id}`, { method: 'PATCH', json: { prompt: value } })); }
    catch (e) { toast((e as Error).message); }
  };

  return (
    <div className="layout" style={{ gridTemplateColumns: 'minmax(0,1fr)' }}>
      <Panel title="Сцены" meta={`${done} из ${list.length} нарисовано${style ? ` · ${style}` : ''}`}
        right={<>
          <Seg value={f} onChange={setF} options={[{ id: 'all', label: 'Все' }, { id: 'todo', label: 'Не нарисованы' }, { id: 'failed', label: 'Ошибки' }]} />
          {done < list.length && <button className="btn primary small" disabled={busy} onClick={() => draw()}><Images size={14} />Нарисовать сцены</button>}
        </>}
        footer={<>{busy ? <span className="row sm muted" style={{ gap: 8 }}><Loader2 size={15} className="spin" />{project?.note}</span> : null}
          <div className="grow"><Bar value={(done / Math.max(list.length, 1)) * 100} /></div>
          <button className="btn primary" onClick={() => setStep('video')}>К видео <ArrowRight size={15} /></button></>}>
        <div className="layout" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))', height: 'auto', gap: 12 }}>
          {shown.map((x) => (
            <div key={x.id} className={`tile ${x.id === id ? 'on' : ''}`} onClick={() => setId(x.id === id ? null : x.id)}>
              <div style={{ position: 'relative' }}>
                <Img rel={x.image} name={x.title || String(x.id)} ratio="16/9" />
                <span style={{ position: 'absolute', top: 8, left: 8 }}><Tag>{x.id}</Tag></span>
                {x.status === 'failed' && <span style={{ position: 'absolute', top: 8, right: 8 }}><Tag tone="red"><AlertCircle size={12} />Ошибка</Tag></span>}
                {x.image && <span style={{ position: 'absolute', top: 8, right: 8 }}><Tag tone="green"><CheckCircle2 size={12} /></Tag></span>}
              </div>
              <div className="row" style={{ gap: 6 }}>
                <span className="sm b ell grow">{x.title}</span><span className="xs muted">{x.duration}с</span>
              </div>
            </div>
          ))}
        </div>
        {!shown.length && <div className="muted sm" style={{ padding: '70px 0', textAlign: 'center' }}>Таких сцен нет</div>}
      </Panel>

      {s && <DetailWindow key={s.id} onClose={() => setId(null)}
        title={<div><h2 style={{ margin: 0 }}>Сцена {s.id} · {s.title}</h2><div className="xs muted">{s.section}</div></div>}
        media={<div className="col" style={{ gap: 16 }}>
          <Img rel={s.image} name={s.title || String(s.id)} ratio="16/9" />
          {s.description && <div className="sm">{s.description}</div>}
        </div>}
        side={<>
          <dl className="kv">
            <dt>План</dt><dd>{s.shot}</dd>
            <dt>Камера</dt><dd>{s.camera}</dd>
            {s.light && <><dt>Свет</dt><dd>{s.light}</dd></>}
            {s.emotion && <><dt>Эмоция</dt><dd>{s.emotion}</dd></>}
            {s.location && <><dt>Место</dt><dd>{s.location}</dd></>}
            <dt>Длительность</dt><dd>{s.duration} с</dd>
          </dl>
          <div className="field"><span>В кадре</span>
            <div className="row" style={{ gap: 12, flexWrap: 'wrap' }}>
              {s.chars.length ? s.chars.map((n) => <span key={n} className="row sm" style={{ gap: 7 }}>
                {portrait(n) ? <span style={{ width: 30 }}><Img rel={portrait(n)} name={n} ratio="1/1" /></span> : <Portrait name={n} hue={hueOf(n)} size={30} />}{n}</span>)
                : <span className="sm muted">Без персонажей</span>}
            </div></div>
          <div className="field"><span>Промпт кадра (для Flow)</span><textarea key={s.id} className="textarea" rows={10} defaultValue={s.prompt} onBlur={(e) => savePrompt(e.target.value)} /></div>
        </>}
        footer={<><span className="grow" />
          <button className="btn primary" disabled={busy} onClick={() => draw([s.id])}><RefreshCw size={15} />{s.image ? 'Нарисовать заново' : 'Нарисовать'}</button></>}
      />}
    </div>
  );
}
