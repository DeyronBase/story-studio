import { useEffect, useState } from 'react';
import { Star, Plus, LogIn, RefreshCw, Loader2 } from 'lucide-react';
import { api } from '../api/client';
import { useApi } from '../api/hooks';
import type { FlowAccount, Settings } from '../api/types';
import { Seg, Tag, Toggle, Select, fmt, toast } from '../components/ui';
import { ago } from '../data/projects';
import { IMAGE_MODELS } from './hostGen';
import FlowProgram from './FlowProgram';

type St = 'ready' | 'quota' | 'login';
const tag: Record<St, [string, string]> = { ready: ['green', 'Готов'], quota: ['red', 'Нет кредитов'], login: ['', 'Нужен вход'] };

function state(a: FlowAccount): St {
  if (a.check !== 'ok') return 'login';
  if (a.exhaustedUntil > Date.now() / 1000 || a.credits === 0) return 'quota';
  return 'ready';
}
const cols = '30px minmax(0,1.2fr) 130px 200px minmax(0,1fr) 96px 46px';

export default function FlowAccounts() {
  const { data, setData, reload } = useApi<{ accounts: FlowAccount[] | null }>('/api/flow/accounts');
  // сервер обновляет кредиты и тариф в фоне при открытии вкладки — перечитываем чуть позже
  useEffect(() => { const t = setTimeout(reload, 15000); return () => clearTimeout(t); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [busy, setBusy] = useState<number | 'add' | null>(null);
  const act = async (n: number | 'add', path: string, ok?: string) => {
    setBusy(n);
    try {
      const a = await api<FlowAccount>(path, { method: 'POST' });
      setData((d) => ({ accounts: [...(d?.accounts ?? []).filter((x) => x.n !== a.n), a].sort((x, y) => x.n - y.n) }));
      if (ok) toast(ok);
    } catch (e) { toast((e as Error).message); } finally { setBusy(null); }
  };
  const st = useApi<Settings>('/api/settings');
  const s = st.data;
  const put = async (patch: Partial<Settings>) => {
    if (s) st.setData({ ...s, ...patch });
    try { st.setData(await api<Settings>('/api/settings', { method: 'PUT', json: patch })); } catch (e) { toast((e as Error).message); st.reload(); }
  };
  const acc = data?.accounts ?? [];
  const max = Math.max(1000, ...acc.map((a) => a.credits ?? 0));
  const live = acc.filter((a) => a.on && state(a) !== 'login');
  const credits = live.reduce((x, a) => x + (a.credits ?? 0), 0);
  const working = acc.filter((a) => a.on && state(a) === 'ready').length;
  if (!s) return null;

  const stats = (
    <div className="grid" style={{ gridTemplateColumns: 'repeat(3,1fr)', gap: 12 }}>
      {[[`${live.length} из ${acc.length}`, 'аккаунтов подключено'], [fmt(credits), 'кредитов на всех'], [`${working}`, 'могут рисовать сейчас']].map(([v, l]) => (
        <div key={l} className="ftile" style={{ gap: 2 }}><div style={{ fontSize: 22, fontWeight: 750 }}>{v}</div><div className="xs muted">{l}</div></div>
      ))}
    </div>
  );
  const head = <div className="trow head" style={{ gridTemplateColumns: cols }}><span /><span>Аккаунт</span><span>Состояние</span><span>Кредиты</span><span>Тариф</span><span /><span>Вкл.</span></div>;
  const table = <>
        {acc.map((a) => {
          const t = state(a);
          return (
            <div key={a.n} className="trow" style={{ gridTemplateColumns: cols, cursor: 'default', opacity: a.on ? 1 : 0.6 }}>
              <span>{a.n === 1 && <Star size={15} fill="var(--amber)" color="var(--amber)" />}</span>
              <div style={{ minWidth: 0 }}><div className="b ell">Аккаунт {a.n}</div><div className="xs muted ell">{a.creditsReset ? `кредиты обновятся ${a.creditsReset}` : a.checkedAt ? `проверено ${ago(a.checkedAt)}` : 'ещё не проверялся'}</div></div>
              <div><Tag tone={tag[t][0]} dot>{tag[t][1]}</Tag></div>
              <div style={{ minWidth: 0 }}>
                <div className="row" style={{ gap: 10 }}><b className="sm" style={{ width: 40 }}>{a.credits == null ? '—' : fmt(a.credits)}</b><div className="bar grow"><div style={{ width: `${((a.credits ?? 0) / max) * 100}%`, background: t === 'quota' ? 'var(--red)' : undefined }} /></div></div>
              </div>
              <span className="row sm" style={{ gap: 8 }}>{a.plan == null ? <span className="muted">—</span> : <>
                <Tag tone={a.plan === 'free' ? '' : 'violet'}>{({ free: 'Бесплатный', plus: 'AI Plus', pro: 'AI Pro', ultra: 'AI Ultra' } as Record<string, string>)[a.plan] ?? a.plan}</Tag>
                <span className="xs muted">{a.can1080 === true ? 'до 1080p' : a.can1080 === false ? 'до 720p' : '1080p — проверится'}</span></>}</span>
              <span>{busy === a.n ? <Loader2 size={15} className="spin" />
                : t === 'login' ? <button className="btn" onClick={() => act(a.n, `/api/flow/accounts/${a.n}/signin`, 'Войдите в Google в открывшемся окне Flow')}><LogIn size={14} />Войти</button>
                : <button className="btn ghost icon" title="Проверить вход и кредиты" onClick={() => act(a.n, `/api/flow/accounts/${a.n}/check`)}><RefreshCw size={14} /></button>}</span>
              <Toggle on={a.on} disabled={busy === a.n} onChange={(v) => act(a.n, `/api/flow/accounts/${a.n}/${v ? 'on' : 'off'}`)} />
            </div>
          );
        })}
  </>;
  const addBtn = <>
        {!acc.length && <div className="srow"><div className="grow lbl muted">Аккаунтов пока нет</div></div>}
        {/* «Добавить» — такой же строкой, как аккаунт, в конце списка */}
        <button className="trow add-row" style={{ gridTemplateColumns: cols }} disabled={busy !== null} onClick={() => act('add', '/api/flow/accounts', 'Новый аккаунт: войдите в Google в открывшемся окне Flow')}>
          <span className="row b" style={{ gridColumn: '1 / -1', justifyContent: 'center', gap: 8 }}>{busy === 'add' ? <Loader2 size={15} className="spin" /> : <Plus size={15} />}Добавить аккаунт</span></button>
  </>;
  const card = (children: React.ReactNode, style?: React.CSSProperties) => <div className="card" style={{ padding: 20, cursor: 'default', ...style }}>{children}</div>;
  const field = (label: string, control: React.ReactNode) => <div className="col" style={{ gap: 6, minWidth: 0 }}><span className="xs muted">{label}</span><div className="full-seg">{control}</div></div>;
  // видео фона — всегда Veo 3.1 Lite: 8 с, 720p/1080p (Omni Flash — только ведущему)
  const fixed = (text: string) => <div className="dd" style={{ cursor: 'default' }}>{text}</div>;

  return (
    <div className="col" style={{ gap: 14, padding: '4px 0', height: '100%', minHeight: 0 }}>
      {card(<><span className="label">Генерация</span>
        <div className="grid" style={{ gridTemplateColumns: 'repeat(4, minmax(0,1fr))', gap: '16px 20px' }}>
          {field('Модель картинок', <Select value={({ nano_banana_2: 'nano_banana_21', nano_banana_pro: 'nano_banana_3' } as Record<string, string>)[s.flow_image_model] ?? s.flow_image_model} onChange={(v) => put({ flow_image_model: v })} options={IMAGE_MODELS} />)}
          {field('Модель видео фона', fixed('Veo 3.1 Lite · ≈10 кр.'))}
          {field('Качество видео', <Seg value={s.flow_video_res === '360p' ? '720p' : s.flow_video_res} onChange={(v) => put({ flow_video_res: v })} options={[{ id: '720p', label: '720p' }, { id: '1080p', label: '1080p' }]} />)}
          {field('Длина клипа', fixed('8 с'))}
          {field('Предел цены одного видео', <Select value={String(s.flow_clip_credits)} onChange={(v) => put({ flow_clip_credits: +v })} options={['10', '20', '30', '50', '100'].map((x) => ({ id: x, label: `${x} кредитов` }))} />)}
          {field('Картинок одновременно', <Seg value={String(s.flow_inflight)} onChange={(v) => put({ flow_inflight: +v })} options={['1', '2', '3', '4'].map((x) => ({ id: x, label: x }))} />)}
          {field('Пауза между заказами', <Seg value={s.flow_pause} onChange={(v) => put({ flow_pause: v })} options={[{ id: 'p1', label: 'до 2 с' }, { id: 'p2', label: '2–4' }, { id: 'p3', label: '4–7' }, { id: 'p4', label: '6–10' }]} />)}
        </div></>)}
      <FlowProgram />
      {stats}
      {/* аккаунты — до самого низа; когда их станет много, список листается внутри */}
      <div className="card" style={{ padding: 20, cursor: 'default', flex: 1, minHeight: 220, display: 'flex', flexDirection: 'column' }}>
        <span className="label">Аккаунты</span>
        {head}
        <div style={{ flex: 1, minHeight: 0, overflow: 'auto' }}>{table}{addBtn}</div>
      </div>
    </div>
  );
}
