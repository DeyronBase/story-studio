import { fileUrl } from '../api/client';
import { Star, Plus, Play } from 'lucide-react';
import type { Story } from '../data/story';
import { projectStatus, projectSteps, stageMark, type Project } from '../data/projects';
import { Score, Shot, Tag, fmt } from './ui';

export const storyStatus: Record<Story['status'], [string, string]> = {
  new: ['Новая', ''], shortlist: ['Шортлист', 'violet'], in_production: ['В работе', 'cyan'], produced: ['Готово', 'green'], rejected: ['Отклонена', 'red'],
};

export function StoryCard({ s, on, onClick, onFav, summary }: { s: Story; on?: boolean; onClick: () => void; onFav?: () => void; summary?: boolean }) {
  return (
    <div className={`card ${on ? 'on' : ''}`} onClick={onClick}>
      <div className="row">
        <Score v={s.score} />
        <div className="grow col" style={{ gap: 3 }}>
          <span className="xs muted ell">{s.subreddit ? `r/${s.subreddit}` : s.source === 'script' ? 'Готовый сценарий' : 'Своя история'}</span>
          <span className="xs dim ell">{s.category}</span>
        </div>
        {onFav && (
          <button className="btn ghost icon" onClick={(e) => { e.stopPropagation(); onFav(); }}>
            <Star size={16} fill={s.favorite ? 'var(--amber)' : 'none'} color={s.favorite ? 'var(--amber)' : 'currentColor'} />
          </button>
        )}
      </div>
      <div className="title">{s.title}</div>
      {summary && <div className="sum">{s.summary}</div>}
      <div className="foot">
        <span>≈ {Math.round(s.minutes)} мин</span><span>·</span><span>{fmt(s.words)} слов</span><span>·</span><span>▲ {fmt(s.upvotes)}</span>
        <span style={{ marginLeft: 'auto' }}><Tag tone={storyStatus[s.status][1]}>{storyStatus[s.status][0]}</Tag></span>
      </div>
    </div>
  );
}

export function ProjectCard({ p, onClick, fill }: { p: Project; onClick: () => void; fill?: boolean }) {
  const [label, tone] = projectStatus[p.status];
  return (
    <div className={`card ${fill ? 'fill-card' : ''}`} onClick={onClick}>
      <Shot hue={p.hue} ratio={fill ? undefined : '16/9'} style={p.cover ? { backgroundImage: `url("${fileUrl(p.cover)}")`, backgroundSize: 'cover', backgroundPosition: 'center' } : undefined}>
        <span className="tl"><Tag tone={tone} dot>{label}</Tag></span>
        {p.duration && <span className="tr"><Tag>{p.duration}</Tag></span>}
        {p.status === 'done' && (
          <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', zIndex: 2 }}>
            <div style={{ width: 44, height: 44, borderRadius: '50%', background: 'rgba(255,255,255,.16)', backdropFilter: 'blur(8px)', display: 'grid', placeItems: 'center' }}><Play size={18} /></div>
          </div>
        )}
      </Shot>
      <div className="title">{p.title}</div>
      <div className="steps-mini">
        {projectSteps.map((s, i) => (
          <i key={s} className={stageMark(p, i)} />
        ))}
      </div>
      <div className="foot"><span className="ell">{p.note}</span><span style={{ marginLeft: 'auto', whiteSpace: 'nowrap' }}>{p.updated}</span></div>
    </div>
  );
}

export function NewCard({ onClick, label = 'Новый проект' }: { onClick: () => void; label?: string }) {
  return (
    <div className="card" onClick={onClick} style={{ cursor: 'pointer', display: 'flex', flexDirection: 'column' }}>
      {/* растягивается на высоту соседних карточек проектов */}
      <div className="shot new" style={{ flex: 1, minHeight: 150, display: 'grid', placeItems: 'center', border: '1px dashed var(--line)' }}>
        <div className="col" style={{ alignItems: 'center', gap: 8 }}><div className="plus"><Plus size={22} /></div><span className="sm b">{label}</span></div>
      </div>
    </div>
  );
}
