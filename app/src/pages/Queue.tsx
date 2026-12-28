import { useEffect, useState } from 'react';
import { ChevronRight, FolderOpen, RotateCcw, Pause, Play, Square, CheckCircle2, AlertCircle, Loader2, Circle, Clock, Radar, FileText, Users, Image as ImageIcon,
  Mic, Clapperboard, Film, UserRound, Palette, Tags, ListChecks, Wrench } from 'lucide-react';
import { useApp } from '../context';
import { api } from '../api/client';
import { useApi } from '../api/hooks';
import { Panel, Tag, elapsed, toast } from '../components/ui';

interface Step { step_key: string; status: string; attempts: number; error_msg: string | null; started_at: number | null; finished_at: number | null }
interface Job {
  id: number; kind: string; title: string | null; status: string; error: string | null; project_id: string | null; project_title: string | null;
  note: string | null; created_at: number; started_at: number | null; finished_at: number | null; steps: Step[]; done: number; total: number;
}

const KIND: Record<string, [string, typeof Radar]> = {
  scan: ['Поиск историй', Radar], recheck: ['Проверка удалённых', Radar], triage: ['Разметка историй', Tags],
  script: ['Сценарий', FileText], script_edit: ['Правка сценария', FileText], plan: ['Персонажи и сцены', Users],
  flowfix: ['Программа Flow', Wrench], draw: ['Картинки', ImageIcon], voice: ['Озвучка', Mic], bgloops: ['Видео-петли фона', Film], render: ['Монтаж', Clapperboard],
  host: ['Ведущий', UserRound], style: ['Стиль', Palette], demo: ['Проверка очереди', ListChecks],
};
const STEP: Record<string, string> = {
  source: 'Текст истории', write: 'Claude пишет сценарий', check: 'Проверка по истории', edit: 'Claude правит сценарий',
  plan: 'Claude продумывает персонажей и сцены', cover: 'Обложка', portraits: 'Портреты героев', scenes: 'Картинки сцен',
  score: 'Оценка историй', info: 'Перепроверка постов', triage: 'Русские заголовки, направления, оценки', voice: 'Озвучка Lumean',
  render: 'Сборка ролика', loops: 'Flow оживляет сцены', variants: 'Портрет', reading: 'Поза «читает»', portrait_hd: 'Портрет в 2K',
  greeting: 'Видео приветствия', loop: 'Петля «читает»', farewell: 'Видео прощания', all: 'Три видео', draw: 'Образцы стилей',
};
const STATUS: Record<string, [string, string]> = {
  queued: ['В очереди', ''], running: ['В работе', 'violet'], paused: ['Пауза', 'amber'], failed: ['Ошибка', 'red'],
  done: ['Готово', 'green'], cancelled: ['Остановлено', ''],
};
const stepName = (k: string) => STEP[k] ?? (k.startsWith('dir:') ? `Направление ${k.slice(4)}` : k);
const stepIcon = (s: string) => s === 'done' ? <CheckCircle2 size={16} color="var(--green)" />
  : s === 'running' ? <Loader2 size={16} className="spin" color="var(--accent-text)" />
  : s === 'error' ? <AlertCircle size={16} color="var(--red)" />
  : s === 'failed' ? <Clock size={16} color="var(--amber)" /> : <Circle size={16} className="muted" />;
const when = (ts: number) => new Date(ts * 1000).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
/** Сколько шло: от начала до конца (или до сейчас) */
const took = (a: number | null, b: number | null) => (a ? elapsed((b ?? Date.now() / 1000) - a) : '');
const live = (j: Job) => ['running', 'queued', 'paused', 'failed'].includes(j.status);
interface Group { key: string; title: string; project: string | null; jobs: Job[]; live: boolean; last: number }
/** Задания одного проекта — в одну группу; задания без проекта — в «Общие» */
const groupJobs = (list: Job[]): Group[] => {
  const m = new Map<string, Group>();
  for (const j of list) {
    const key = j.project_id ?? '';
    const g = m.get(key) ?? { key, title: j.project_title || (key ? 'Проект' : 'Общие задания'), project: j.project_id, jobs: [], live: false, last: 0 };
    g.jobs.push(j); g.live ||= live(j); g.last = Math.max(g.last, j.created_at);
    m.set(key, g);
  }
  return [...m.values()].sort((a, b) => b.last - a.last);
};
/** Сводный статус группы: что важнее всего видно сразу */
const groupStatus = (g: Group) => ['running', 'failed', 'paused', 'queued'].find((s) => g.jobs.some((j) => j.status === s))
  ?? (g.jobs.every((j) => j.status === 'cancelled') ? 'cancelled' : 'done');

/** Очередь: сверху — что сейчас и сколько; слева — задания (текущие отдельно от завершённых); справа — подробно выбранное. */
export default function Queue() {
  const { openProject, resVersion } = useApp();
  const jobs = useApi<Job[]>('/api/jobs', [resVersion]);
  const [sel, setSel] = useState<number | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const list = jobs.data ?? [];
  const active = list.some((j) => j.status === 'running' || j.status === 'queued');
  useEffect(() => {
    const t = setInterval(() => jobs.reload(), active ? 3000 : 10000);
    return () => clearInterval(t);
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps
  const groups = groupJobs(list);
  const now = groups.filter((g) => g.live);
  const past = groups.filter((g) => !g.live);
  const cur = list.find((j) => j.id === sel) ?? list.find(live) ?? list[0];
  const isOpen = (g: Group) => open[g.key] ?? (g.live || g.jobs.some((j) => j.id === cur?.id));
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const stats: [string, number, string][] = [
    ['В работе', list.filter((j) => j.status === 'running').length, 'var(--accent-text)'],
    ['В очереди', list.filter((j) => j.status === 'queued' || j.status === 'paused').length, 'var(--cyan)'],
    ['Ошибки', list.filter((j) => j.status === 'failed').length, '#ff6b81'],
    ['Готово сегодня', list.filter((j) => j.status === 'done' && (j.finished_at ?? j.created_at) * 1000 >= +today).length, 'var(--green)'],
  ];

  const act = async (j: Job, action: string) => {
    try { await api(`/api/jobs/${j.id}/${action}`, { method: 'POST' }); await jobs.reload(); }
    catch (e) { toast((e as Error).message); }
  };
  const row = (j: Job) => {
    const [label, tone] = STATUS[j.status] ?? [j.status, ''];
    const [kname, Icon] = KIND[j.kind] ?? [j.kind, ListChecks];
    const running = j.steps.find((s) => s.status === 'running');
    const pct = j.total ? Math.round((j.done / j.total) * 100) : 0;
    return (
      <div key={j.id} className={`list-item ${cur?.id === j.id ? 'on' : ''}`} style={{ gap: 14, padding: '10px 14px 10px 44px' }} onClick={() => setSel(j.id)}>
        <span className="score s" style={{ background: 'rgba(139,108,255,.14)', color: 'var(--accent-text)' }}><Icon size={16} /></span>
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="b ell">{j.title || kname}</div>
          <div className="xs muted ell">{[j.status === 'running' ? (j.note || (running && stepName(running.step_key))) : null, when(j.created_at)].filter(Boolean).join(' · ')}</div>
        </div>
        <div className="col" style={{ gap: 5, width: 150, flexShrink: 0 }}>
          <div style={{ height: 5, borderRadius: 3, background: 'var(--surface-2)', overflow: 'hidden' }}>
            <div style={{ width: `${j.status === 'done' ? 100 : pct}%`, height: '100%', background: j.status === 'failed' ? 'var(--red)' : j.status === 'done' ? 'var(--green)' : 'var(--grad)' }} /></div>
          <span className="xs muted">{j.done} из {j.total} · {took(j.started_at, j.status === 'running' ? null : j.finished_at) || '—'}</span>
        </div>
        <span style={{ width: 130, flexShrink: 0, display: 'flex', justifyContent: 'center' }}><Tag tone={tone} dot>{label}</Tag></span>
        <span className="row" style={{ gap: 2, width: 120, justifyContent: 'flex-end', flexShrink: 0 }} onClick={(e) => e.stopPropagation()}>
          {j.status === 'failed' && <button className="btn small" onClick={() => act(j, 'retry')}><RotateCcw size={14} />Повторить</button>}
          {(j.status === 'running' || j.status === 'queued') && <button className="btn ghost icon" title="Пауза" onClick={() => act(j, 'pause')}><Pause size={15} /></button>}
          {j.status === 'paused' && <button className="btn ghost icon" title="Продолжить" onClick={() => act(j, 'resume')}><Play size={15} /></button>}
          {['running', 'queued', 'paused'].includes(j.status) && <button className="btn ghost icon" title="Остановить" onClick={() => act(j, 'cancel')}><Square size={14} /></button>}
        </span>
      </div>
    );
  };

  const group = (g: Group) => {
    const st = groupStatus(g);
    const [label, tone] = STATUS[st] ?? [st, ''];
    const done = g.jobs.reduce((a, j) => a + (j.status === 'done' ? j.total : j.done), 0);
    const total = g.jobs.reduce((a, j) => a + j.total, 0);
    const pct = st === 'done' ? 100 : total ? Math.round((done / total) * 100) : 0;
    const run = g.jobs.find((j) => j.status === 'running');
    const o = isOpen(g);
    return (
      <div key={g.key} className="col" style={{ gap: 2 }}>
        <div className="list-item" style={{ gap: 14, padding: '12px 14px' }} onClick={() => setOpen({ ...open, [g.key]: !o })}>
          <ChevronRight size={16} className="muted" style={{ flexShrink: 0, transition: 'transform .15s', transform: o ? 'rotate(90deg)' : 'none' }} />
          <span className="score s" style={{ background: 'rgba(62,214,240,.12)', color: 'var(--cyan)' }}><FolderOpen size={16} /></span>
          <div className="grow" style={{ minWidth: 0 }}>
            <div className="b ell">{g.title}</div>
            <div className="xs muted ell">{[`заданий ${g.jobs.length}`, run ? (KIND[run.kind] ?? [run.kind])[0] : null, when(g.last)].filter(Boolean).join(' · ')}</div>
          </div>
          <div className="col" style={{ gap: 5, width: 150, flexShrink: 0 }}>
            <div style={{ height: 5, borderRadius: 3, background: 'var(--surface-2)', overflow: 'hidden' }}>
              <div style={{ width: `${pct}%`, height: '100%', background: st === 'failed' ? 'var(--red)' : st === 'done' ? 'var(--green)' : 'var(--grad)' }} /></div>
            <span className="xs muted">{pct}%</span>
          </div>
          <span style={{ width: 130, flexShrink: 0, display: 'flex', justifyContent: 'center' }}><Tag tone={tone} dot>{label}</Tag></span>
          <span className="row" style={{ gap: 2, width: 120, justifyContent: 'flex-end', flexShrink: 0 }} onClick={(e) => e.stopPropagation()}>
            {g.project && <button className="btn ghost icon" title="Открыть проект" onClick={() => openProject(g.project!)}><FolderOpen size={15} /></button>}
          </span>
        </div>
        {o && <div className="col" style={{ gap: 2, marginBottom: 6 }}>{g.jobs.map(row)}</div>}
      </div>
    );
  };

  const [ckname, CIcon] = cur ? KIND[cur.kind] ?? [cur.kind, ListChecks] : ['', ListChecks];
  return (
    <div className="full" style={{ display: 'grid', gridTemplateRows: 'auto minmax(0,1fr)', gap: 16 }}>
      <div className="grid" style={{ gridTemplateColumns: 'repeat(4, minmax(0,1fr))', gap: 16 }}>
        {stats.map(([t, v, c]) => (
          <div key={t} className="card" style={{ padding: '16px 20px', cursor: 'default', flexDirection: 'row', alignItems: 'center', gap: 14 }}>
            <span style={{ fontSize: 26, fontWeight: 750, color: c, minWidth: 36 }}>{v}</span><span className="sm muted">{t}</span>
          </div>
        ))}
      </div>
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) 440px', gap: 16, minHeight: 0 }}>
        <Panel title="Задания" meta={`${list.length}`}>
          {jobs.data && !list.length && <div className="muted sm" style={{ padding: '60px 0', textAlign: 'center' }}>Заданий пока нет</div>}
          {now.length > 0 && <><div className="label" style={{ margin: '0 4px 6px' }}>Сейчас</div><div className="col" style={{ gap: 4, marginBottom: 16 }}>{now.map(group)}</div></>}
          {past.length > 0 && <><div className="label" style={{ margin: '0 4px 6px' }}>Завершённые</div><div className="col" style={{ gap: 4 }}>{past.map(group)}</div></>}
        </Panel>

        <Panel className="glow" title={cur ? (cur.title || ckname) : 'Задание'}
          footer={cur && (cur.project_id || ['failed', 'running', 'queued', 'paused'].includes(cur.status)) ? <>
            <span className="grow" />
            {cur.status === 'failed' && <button className="btn" onClick={() => act(cur, 'retry')}><RotateCcw size={14} />Повторить</button>}
            {['running', 'queued', 'paused'].includes(cur.status) && <button className="btn" onClick={() => act(cur, 'cancel')}><Square size={14} />Остановить</button>}
            {cur.project_id && <button className="btn primary" onClick={() => openProject(cur.project_id!)}>Открыть проект</button>}</> : undefined}>
          {cur ? (
            <div className="col" style={{ gap: 16 }}>
              <div className="row" style={{ gap: 12 }}>
                <span className="score" style={{ background: 'rgba(139,108,255,.16)', color: 'var(--accent-text)' }}><CIcon size={18} /></span>
                <div className="grow" style={{ minWidth: 0 }}>
                  <div className="sm b ell">{ckname}{cur.project_title ? ` · ${cur.project_title}` : ''}</div>
                  <div className="xs muted">создано {when(cur.created_at)}{cur.started_at ? <>{' · '}{cur.status === 'running' ? 'идёт' : 'заняло'}{' '}{took(cur.started_at, cur.status === 'running' ? null : cur.finished_at)}</> : ''}</div>
                </div>
                <Tag tone={(STATUS[cur.status] ?? ['', ''])[1]} dot>{(STATUS[cur.status] ?? [cur.status])[0]}</Tag>
              </div>
              {cur.note && <div className="sm" style={{ padding: '10px 12px', borderRadius: 10, background: 'rgba(139,108,255,.08)', border: '1px solid rgba(139,108,255,.2)' }}>{cur.note}</div>}
              {cur.error && <div className="doc-flag"><AlertCircle size={14} />{cur.error}</div>}
              <div className="col" style={{ gap: 0 }}>
                <span className="label" style={{ margin: '0 0 8px' }}>Шаги</span>
                {cur.steps.map((s, n) => (
                  <div key={n} className="row sm" style={{ alignItems: 'flex-start', gap: 12, padding: '10px 0', borderBottom: n < cur.steps.length - 1 ? '1px solid var(--line)' : 0 }}>
                    <span style={{ flexShrink: 0, marginTop: 1 }}>{stepIcon(s.status)}</span>
                    <div className="grow" style={{ minWidth: 0 }}>
                      <div>{stepName(s.step_key)}</div>
                      {s.error_msg && <div className="xs" style={{ color: s.status === 'error' ? 'var(--red)' : 'var(--amber)', marginTop: 2 }}>{s.error_msg}</div>}
                    </div>
                    <span className="xs muted" style={{ flexShrink: 0 }}>{[s.attempts > 1 ? `попыток ${s.attempts}` : '', took(s.started_at, s.status === 'running' ? null : s.finished_at)].filter(Boolean).join(' · ')}</span>
                  </div>
                ))}
              </div>
            </div>
          ) : <div className="muted sm">Выберите задание</div>}
        </Panel>
      </div>
    </div>
  );
}
