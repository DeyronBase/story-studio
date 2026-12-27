import { Zoomable } from '../components/Zoom';
import { useEffect, useState } from 'react';
import { Images, Loader2, RefreshCw, Check, Trash2 } from 'lucide-react';
import { useApi } from '../api/hooks';
import { api, fileUrl } from '../api/client';
import type { Host, Style } from '../api/types';
import { useApp } from '../context';
import { Panel, Portrait, Seg, Shot, ask, hueOf, toast } from '../components/ui';
import Voices, { VoiceFilters, type VoiceFilter } from './Voices';
import HostPanel from './HostPanel';
import StyleModal from './StyleModal';

function Empty({ text }: { text: string }) {
  return <div className="muted sm" style={{ gridColumn: '1 / -1', padding: '60px 0', textAlign: 'center' }}>{text}</div>;
}

function Picture({ src, name, ratio = '4/3' }: { src?: string; name: string; ratio?: string }) {
  return src
    ? <div className="shot" style={{ aspectRatio: ratio, backgroundImage: `url("${src}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} />
    : <Shot hue={hueOf(name)} ratio={ratio}><div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', zIndex: 2 }}><Portrait name={name} hue={hueOf(name)} size={72} /></div></Shot>;
}

export default function Resources() {
  const { resTab: t, setResTab: setT, resVersion } = useApp();
  const [sel, setSel] = useState<string | null>(null);
  const [openStyle, setOpenStyle] = useState<Style | null>(null);
  const hosts = useApi<Host[]>(t === 'hosts' ? '/api/resources/hosts' : null, [t, resVersion]);
  const styles = useApi<Style[]>(t === 'styles' ? '/api/resources/styles' : null, [t, resVersion]);
  const openHost = hosts.data?.find((h) => h.id === sel && h.status !== 'choose' && h.portrait);
  // пока Flow рисует ведущего или образцы стилей — списки перечитываются
  const busyHosts = hosts.data?.some((h) => h.status === 'drawing');
  const busyStyles = styles.data?.some((s) => !s.image);
  useEffect(() => { if (!busyHosts) return; const i = setInterval(() => hosts.reload(), 4000); return () => clearInterval(i); }, [busyHosts]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!busyStyles) return; const i = setInterval(() => styles.reload(), 6000); return () => clearInterval(i); }, [busyStyles]); // eslint-disable-line react-hooks/exhaustive-deps

  const post = async (path: string, ok: string, json: unknown = {}) => {
    try { await api(path, { method: 'POST', json }); toast(ok); hosts.reload(); styles.reload(); } catch (e) { toast((e as Error).message); }
  };
  // фильтры голосов: по умолчанию все языки и любой пол; язык запоминается — «Добавить голос» откроется на нём
  const [vf, setVfState] = useState<VoiceFilter>({ lang: 'all', sex: '', fav: false });
  const setVf = (f: VoiceFilter) => { localStorage.setItem('voicesLang', f.lang); setVfState(f); };
  const removeHost = async (h: Host) => {
    try { await api(`/api/hosts/${h.id}`, { method: 'DELETE' }); toast(`Ведущий «${h.name}» удалён`); hosts.reload(); } catch (e) { toast((e as Error).message); }
  };

  return (
    <Panel className="full" title={<Seg value={t} onChange={(v) => { setT(v); setSel(null); }} options={[{ id: 'hosts', label: 'Ведущие' }, { id: 'voices', label: 'Голоса' }, { id: 'styles', label: 'Стили' }]} />}
      right={t === 'voices' ? <VoiceFilters f={vf} set={setVf} /> : undefined}>
      {t === 'voices' ? <Voices f={vf} /> : <div className="layout" style={{ gridTemplateColumns: 'minmax(0,1fr)', height: '100%' }}>
      <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(250px, 1fr))', padding: 2, alignContent: 'start', overflow: 'auto', minHeight: 0 }}>
        {t === 'hosts' && hosts.data && (hosts.data.length ? hosts.data.map((h) => h.status === 'choose' || (h.status === 'drawing' && !h.portrait) ? (
          <div key={h.id} className="card" style={{ gridColumn: '1 / -1' }}>
            <div className="row"><div className="grow"><div className="b">{h.name}</div><div className="xs muted">{h.status === 'drawing' ? <span className="row" style={{ gap: 6 }}><Loader2 size={13} className="spin" />{h.note}</span> : 'Подходит портрет?'}</div></div>
              {h.status === 'choose' && <>
                <button className="btn small" onClick={() => post(`/api/hosts/${h.id}/redraw`, 'Flow рисует другой вариант')}><RefreshCw size={14} />Другой вариант</button>
                <button className="btn primary small" onClick={() => post(`/api/hosts/${h.id}/choose`, 'Портрет выбран — Flow рисует позу «читает»', { n: h.variants.length })}>Подходит</button></>}</div>
            <div style={{ width: 'min(720px, 100%)', marginTop: 10 }}>
              {h.variants.length
                ? <Zoomable src={fileUrl(h.variants[h.variants.length - 1]) ?? ''}><Picture src={fileUrl(h.variants[h.variants.length - 1])} name={h.name} ratio="16/9" /></Zoomable>
                : <div className="shot" style={{ aspectRatio: '16/9', display: 'grid', placeItems: 'center' }}><Loader2 size={18} className="spin muted" /></div>}
            </div>
          </div>
        ) : (
          <div key={h.id} className={`card ${sel === h.id ? 'on' : ''}`} onClick={() => setSel(h.id)}>
            <Picture src={fileUrl(h.portrait)} name={h.name} ratio="16/9" />
            <div className="row" style={{ alignItems: 'flex-start' }}><div className="grow" style={{ minWidth: 0 }}><div className="b">{h.name}</div>
              <div className="xs muted ell">{h.status === 'drawing' ? <span className="row" style={{ gap: 5 }}><Loader2 size={12} className="spin" />{h.note}</span>
                : h.status === 'ready' ? <span className="row" style={{ gap: 5 }}><Check size={12} />{h.note}</span> : h.desc}</div></div>
              <button className="btn ghost icon" title="Удалить ведущего" onClick={async (e) => { e.stopPropagation(); if (await ask(`Удалить ведущего «${h.name}» вместе с картинками и роликами?`, { ok: 'Удалить', danger: true })) removeHost(h); }}><Trash2 size={14} /></button></div>
          </div>
        )) : <Empty text="Ведущих пока нет" />)}

        {t === 'styles' && styles.data?.some((x) => !x.image) && <div className="row" style={{ gridColumn: '1 / -1' }}>
          <span className="grow" />
          <button className="btn small" onClick={() => post('/api/resources/styles/draw', 'Flow рисует образцы — ход работы в «Очереди»')}><Images size={14} />Нарисовать образцы</button>
        </div>}
        {t === 'styles' && styles.data?.map((s) => (
          <div key={s.id} className="card" style={{ cursor: 'pointer' }} onClick={() => setOpenStyle(s)}>
            {s.image ? <Picture src={fileUrl(s.image)} name={s.name} />
              : <div className="shot" style={{ aspectRatio: '4/3', display: 'grid', placeItems: 'center' }}><Loader2 size={18} className="spin muted" /></div>}
            <div className="row" style={{ alignItems: 'flex-start' }}>
              <div className="grow" style={{ minWidth: 0 }}><div className="b">{s.name}</div><div className="xs muted ell">{s.desc}</div></div>
            </div>
          </div>
        ))}
      </div>
      {openStyle && <StyleModal style={openStyle} onClose={() => setOpenStyle(null)} onAdded={() => styles.reload()} />}
      {t === 'hosts' && openHost && <HostPanel key={openHost.id} h={openHost} onClose={() => setSel(null)} onChanged={() => hosts.reload()} />}
      </div>}
    </Panel>
  );
}
