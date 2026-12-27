import { useEffect, useState, type ReactNode } from 'react';
import { Play, Star, ListPlus, ListChecks, X, RotateCcw, ExternalLink, ShieldCheck, ShieldAlert, Trash2 } from 'lucide-react';
import { useApp, dirOf } from '../context';
import type { Story } from '../data/story';
import { api } from '../api/client';
import { openUrl } from '../api/open';
import { Panel, Ring, Tag, ask, fmt, plural, scoreTone, toast } from '../components/ui';
import { storyStatus } from '../components/cards';

const axes: [keyof NonNullable<Story['scores']>, string][] = [
  ['conflict', 'Конфликт'], ['emotion', 'Эмоции'], ['intrigue', 'Интрига'], ['twists', 'Повороты'], ['resolution', 'Развязка'], ['length', 'Длина'], ['visual', 'Визуальность'],
];

/** Текст поста с Reddit: **жирный** — жирным, [ссылка](адрес) — открывается в браузере; остальное как есть. */
function Md({ text }: { text: string }) {
  const out: ReactNode[] = [];
  const re = /\*\*([^*\n]+)\*\*|\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)/g;
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const url = m[3];
    out.push(m[1] != null ? <b key={m.index}>{m[1]}</b>
      : <a key={m.index} style={{ color: 'var(--accent-text)', cursor: 'pointer' }} onClick={() => openUrl(url)}>{m[2]}</a>);
    last = re.lastIndex;
  }
  out.push(text.slice(last));
  return <>{out}</>;
}

export default function StoryView({ id }: { id: string }) {
  const { stories, updateStory, newProject, openProject, directions, back, reloadStories } = useApp();
  const short = stories.find((x) => x.id === id);
  const [full, setFull] = useState<Story | null>(null);
  useEffect(() => { api<Story & { titleRu?: string }>(`/api/stories/${id}`).then((x) => setFull({ ...x, title: x.titleRu || x.title, titleEn: x.title })).catch((e) => toast(e.message)); }, [id]);
  if (!short) return null;
  const s: Story = { ...short, parts: full?.parts ?? short.parts };
  const d = dirOf(directions, s);
  const mins = Math.round(s.minutes);
  const listed = s.status === 'shortlist';
  const proj = s.projectId ? { id: s.projectId } : null;

  return (
    <div className="full layout" style={{ gridTemplateRows: 'auto minmax(0,1fr)', gridTemplateColumns: 'minmax(0,1fr) 360px' }}>
      <section className="panel glow hero" style={{ gridColumn: 'span 2', padding: '20px 22px' }}>
        <div className="row" style={{ position: 'relative', gap: 20 }}>
          <Ring value={s.score} size={78} />
          <div className="grow" style={{ minWidth: 0 }}>
            <div className="row" style={{ gap: 6, marginBottom: 9, flexWrap: 'wrap' }}>
              <Tag tone={storyStatus[s.status][1]} dot>{storyStatus[s.status][0]}</Tag>
              <span className="tag" style={{ background: `${d.color}22`, color: d.color }}>{d.name}</span>
              {s.scores && <Tag tone={s.hasResolution ? 'green' : 'amber'}>{s.hasResolution ? 'Есть развязка' : 'Без развязки'}</Tag>}
              {s.status === 'rejected' && s.rejectReason && <Tag tone="red">{s.rejectReason}</Tag>}
            </div>
            <div style={{ fontSize: 19, fontWeight: 700, lineHeight: 1.3 }}>{s.title}</div>
            {s.titleEn && s.titleEn !== s.title && <div className="sm muted" style={{ marginTop: 4 }}>{s.titleEn}</div>}
            <div className="sm muted" style={{ marginTop: 6 }}>{s.subreddit ? `r/${s.subreddit} · ${s.author} · ` : `${s.source === 'script' ? 'Готовый сценарий' : 'Своя история'} · `}{s.date} · {fmt(s.words)} слов{s.parts.length > 1 ? ` · ${s.parts.length} ${plural(s.parts.length, 'часть', 'части', 'частей')}` : ''} · видео ≈ {mins} мин</div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <button className="btn icon" title="В избранное" onClick={() => updateStory(s.id, { favorite: !s.favorite })}><Star size={16} fill={s.favorite ? 'var(--amber)' : 'none'} color={s.favorite ? 'var(--amber)' : 'currentColor'} /></button>
            {proj ? <button className="btn primary" onClick={() => openProject(proj.id)}><Play size={16} />Открыть проект</button> : <>
              {s.status === 'rejected'
                ? <button className="btn" onClick={() => { updateStory(s.id, { status: 'new' }); toast('История возвращена'); }}><RotateCcw size={15} />Вернуть</button>
                : <button className="btn icon" title="Отклонить" onClick={() => { updateStory(s.id, { status: 'rejected' }); toast('История отклонена'); }}><X size={16} /></button>}
              <button className="btn icon" title="Удалить историю" onClick={async () => {
                if (!await ask('Удалить историю из программы?', { ok: 'Удалить', danger: true })) return;
                try { await api(`/api/stories/${s.id}`, { method: 'DELETE' }); toast('История удалена'); back(); reloadStories(); } catch (e) { toast((e as Error).message); }
              }}><Trash2 size={16} /></button>
              {(s.status === 'new' || listed) && <button className="btn" style={{ width: 150, ...(listed ? { color: 'var(--accent-text)', borderColor: 'rgba(139,108,255,.5)', background: 'rgba(139,108,255,.14)' } : {}) }}
                onClick={() => { updateStory(s.id, { status: listed ? 'new' : 'shortlist' }); toast(listed ? 'Убрано из шортлиста' : 'Добавлено в шортлист'); }}>
                {listed ? <ListChecks size={15} /> : <ListPlus size={15} />}{listed ? 'В шортлисте' : 'В шортлист'}</button>}
              {s.status !== 'rejected' && <button className="btn primary" onClick={() => newProject(s.id)}><Play size={16} />Создать проект</button>}
            </>}
          </div>
        </div>
      </section>

      <Panel title="Текст истории">
        <div style={{ maxWidth: 920, margin: '0 auto', paddingTop: 6 }}>
          {s.parts.length ? s.parts.map((p, i) => {
            const c = p.kind === 'original' ? '#8b6cff' : p.kind === 'update' ? 'var(--cyan)' : 'var(--amber)';
            return (
              <div key={i} className="part" style={{ paddingBottom: 28 }}>
                <span className="dot" style={{ borderColor: c, boxShadow: `0 0 10px ${c}` }} />
                <div className="row sm" style={{ marginBottom: 8 }}>
                  <b style={{ color: c }}>{p.kind === 'original' ? 'Оригинальный пост' : p.kind === 'update' ? `Обновление ${s.parts.slice(0, i + 1).filter((x) => x.kind === 'update').length}` : 'Комментарий автора'}</b>
                  {p.kind !== 'original' && <span className="xs muted ell" style={{ maxWidth: 420 }}>{p.title}</span>}
                  <span className="muted xs" style={{ marginLeft: 'auto' }}>{p.date} · {fmt(p.words)} слов</span>
                </div>
                <div className="reading" style={{ fontSize: 15.5, lineHeight: 1.85, whiteSpace: 'pre-wrap' }}><Md text={p.excerpt} />{!full && p.excerpt.length >= 400 ? '…' : ''}</div>
              </div>
            );
          }) : <div className="muted">{s.rejectReason}</div>}
        </div>
      </Panel>

      <Panel title="Об истории">
        {s.summary && <><span className="label">Кратко</span><div className="reading" style={{ fontSize: 13, marginBottom: 18 }}>{s.summary}</div></>}
        <span className="label">Оценка ИИ</span>
        {s.scores ? (
          <div className="col" style={{ gap: 9, marginBottom: 20 }}>
            {axes.map(([k, l]) => (
              <div key={k} className="axis">
                <span className="dim">{l}</span>
                <div className="bar"><div style={{ width: `${s.scores![k]}%`, background: scoreTone(s.scores![k]).fg }} /></div>
                <b style={{ textAlign: 'right' }}>{s.scores![k]}</b>
              </div>
            ))}
          </div>
        ) : s.quickScore && s.score ? <div className="row sm" style={{ marginBottom: 20 }}><span className="grow dim">Быстрая оценка</span><b>{s.score}</b></div>
          : <div className="sm muted" style={{ marginBottom: 20 }}>Ещё не оценена</div>}
        <span className="label">Источник</span>
        <dl className="kv">
          {s.subreddit ? <>
            <dt>Голоса</dt><dd>{fmt(s.upvotes)}</dd>
            <dt>Комментарии</dt><dd>{fmt(s.comments)}</dd>
            <dt>Проверено</dt><dd className="row" style={{ justifyContent: 'flex-end', gap: 6 }}>
              {s.deleted ? <><ShieldAlert size={14} color="var(--red)" />удалено автором</> : <><ShieldCheck size={14} color="var(--green)" />не удалено</>}
            </dd>
            <dt>Оригинал</dt><dd><a className="row" style={{ justifyContent: 'flex-end', gap: 6, color: 'var(--accent-text)', cursor: 'pointer' }} onClick={() => s.url && openUrl(s.url)}>Reddit <ExternalLink size={13} /></a></dd>
          </> : <><dt>Источник</dt><dd>добавлена вручную</dd></>}
        </dl>
      </Panel>
    </div>
  );
}
