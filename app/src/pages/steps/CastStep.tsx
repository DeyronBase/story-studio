import { useEffect, useState } from 'react';
import { Wand2, ArrowRight, CheckCircle2, Loader2, Images } from 'lucide-react';
import { useApp } from '../../context';
import { api, fileUrl } from '../../api/client';
import DetailWindow from '../../components/DetailWindow';
import { Zoomable } from '../../components/Zoom';
import { Panel, Portrait, Shot, Tag, hueOf, toast } from '../../components/ui';
import { isBusy } from '../../data/projects';

export interface PlanChar { id: string; name: string; role?: string; age?: string; gender?: string; look?: string; hair?: string; outfit?: string; traits?: string; portrait: string | null }
export interface PlanScene { id: number; section: string; title: string; description: string; shot: string; camera: string; light: string; emotion: string; location: string; chars: string[]; duration: number; prompt: string; status: string; image: string | null }
export interface Plan { characters: PlanChar[]; scenes: PlanScene[]; style?: string }

/** План сцен проекта; перечитывается, когда меняется состояние проекта (агент или Flow закончили работу). */
export function usePlan(pid: string) {
  const { projects } = useApp();
  const p = projects.find((x) => x.id === pid);
  const [plan, setPlan] = useState<Plan | null | undefined>(undefined);
  useEffect(() => { api<Plan | null>(`/api/projects/${pid}/plan`).then(setPlan).catch((e) => toast(e.message)); }, [pid, p?.status, p?.note]);
  // пока Flow рисует — готовые портреты и сцены появляются сами, без перезахода в проект
  useEffect(() => {
    if (p?.status !== 'running') return;
    const t = setInterval(() => api<Plan | null>(`/api/projects/${pid}/plan`).then(setPlan).catch(() => {}), 5000);
    return () => clearInterval(t);
  }, [pid, p?.status]);
  const busy = isBusy(p);
  return { plan, setPlan, project: p, busy };
}

export const Img = ({ rel, name, ratio }: { rel: string | null; name: string; ratio: string }) => {
  const src = rel ? fileUrl(rel) : undefined;
  return src
    ? <Zoomable src={src}><div className="shot" style={{ aspectRatio: ratio, backgroundImage: `url("${src}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} /></Zoomable>
    : <Shot hue={hueOf(name)} ratio={ratio}><div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', zIndex: 2 }}><Portrait name={name} hue={hueOf(name)} size={58} /></div></Shot>;
};

export default function CastStep({ pid }: { pid: string }) {
  const { setStep, reloadProjects } = useApp();
  const { plan, setPlan, project, busy } = usePlan(pid);
  const [id, setId] = useState<string | null>(null);
  if (plan === undefined) return null;
  if (!plan) {
    return <Panel className="glow" title="Персонажи"><div className="muted sm" style={{ padding: '70px 0', textAlign: 'center' }}>
      {busy ? <span className="row" style={{ gap: 8, justifyContent: 'center' }}><Loader2 size={15} className="spin" />{project?.note}</span> : 'Персонажи появятся после утверждения сценария'}
    </div></Panel>;
  }
  const list = plan.characters;
  const c = list.find((x) => x.id === id);
  const done = list.filter((x) => x.portrait).length;
  const scenesOf = (name: string) => plan.scenes.filter((s) => s.chars.includes(name)).length;

  const draw = async (cast_ids?: string[]) => {
    try { await api(`/api/projects/${pid}/draw`, { method: 'POST', json: { only: 'cast', ...(cast_ids ? { cast_ids } : {}) } }); toast('Flow рисует портреты'); reloadProjects(); }
    catch (e) { toast((e as Error).message); }
  };
  const save = async (field: keyof PlanChar, value: string) => {
    if (!c || (c[field] ?? '') === value) return;
    try { setPlan(await api<Plan>(`/api/projects/${pid}/plan/characters/${c.id}`, { method: 'PATCH', json: { [field]: value } })); }
    catch (e) { toast((e as Error).message); }
  };

  return (
    <div className="layout" style={{ gridTemplateColumns: 'minmax(0,1fr)' }}>
      <Panel title="Персонажи" meta={`портретов ${done} из ${list.length}`}
        right={done < list.length ? <button className="btn primary small" disabled={busy} onClick={() => draw()}><Images size={14} />Нарисовать портреты</button> : undefined}
        footer={<>{busy && <span className="row sm muted" style={{ gap: 8 }}><Loader2 size={15} className="spin" />{project?.note}</span>}<span className="grow" /><button className="btn primary" onClick={() => setStep('scenes')}>К сценам <ArrowRight size={15} /></button></>}>
        <div className="layout" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))', height: 'auto', gap: 12 }}>
          {list.map((x) => (
            <div key={x.id} className={`tile ${x.id === id ? 'on' : ''}`} onClick={() => setId(x.id === id ? null : x.id)}>
              <div style={{ position: 'relative' }}>
                <Img rel={x.portrait} name={x.name} ratio="16/10" />
                {x.portrait && <span className="tr" style={{ position: 'absolute', top: 8, right: 8 }}><Tag tone="green"><CheckCircle2 size={12} />Портрет</Tag></span>}
              </div>
              <div className="row" style={{ gap: 6 }}>
                <span className="sm b ell grow">{x.name}</span><span className="xs muted">{scenesOf(x.name)} сц.</span>
              </div>
            </div>
          ))}
        </div>
      </Panel>

      {c && <DetailWindow key={c.id} onClose={() => setId(null)}
        title={<div><h2 style={{ margin: 0 }}>{c.name}</h2><div className="xs muted">{[c.role, c.gender === 'Ж' ? 'женщина' : c.gender === 'М' ? 'мужчина' : '', c.age].filter(Boolean).join(' · ')} · в {scenesOf(c.name)} сценах</div></div>}
        media={<Img rel={c.portrait} name={c.name} ratio="16/9" />}
        side={<>
          <div className="field"><span>Внешность</span><textarea key={c.id + 'l'} className="textarea" rows={4} defaultValue={c.look} onBlur={(e) => save('look', e.target.value)} /></div>
          <div className="field"><span>Волосы</span><textarea key={c.id + 'h'} className="textarea" rows={2} defaultValue={c.hair} onBlur={(e) => save('hair', e.target.value)} /></div>
          <div className="field"><span>Одежда</span><textarea key={c.id + 'o'} className="textarea" rows={2} defaultValue={c.outfit} onBlur={(e) => save('outfit', e.target.value)} /></div>
          <div className="field"><span>Характер</span><textarea key={c.id + 't'} className="textarea" rows={2} defaultValue={c.traits} onBlur={(e) => save('traits', e.target.value)} /></div>
        </>}
        footer={<><span className="grow" />
          <button className="btn primary" disabled={busy} onClick={() => draw([c.id])}><Wand2 size={15} />{c.portrait ? 'Перерисовать портрет' : 'Нарисовать портрет'}</button></>}
      />}
    </div>
  );
}
