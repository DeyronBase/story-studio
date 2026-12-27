import { useEffect, useMemo, useState } from 'react';
import { Search, Star } from 'lucide-react';
import { useApp, dirOf } from '../context';
import { Panel, Score, Seg, Select, Tag, fmt, plural } from '../components/ui';
import { storyStatus } from '../components/cards';

// ширины колонок постоянные — при фильтрах столбцы не съезжают
const cols = '58px minmax(0,1fr) 190px 80px 80px 110px 36px';
type F = 'all' | 'new' | 'short' | 'fav' | 'rej';

export default function Stories() {
  const { stories, storiesLoaded, updateStory, openStory, directions, reloadStories } = useApp();
  const storyDir = (s: Parameters<typeof dirOf>[1]) => dirOf(directions, s);
  useEffect(() => { reloadStories(); }, [reloadStories]);
  const [f, setF] = useState<F>('all');
  const [dir, setDir] = useState('');
  const [sort, setSort] = useState<'score' | 'date' | 'words'>('score');
  const [q, setQ] = useState('');
  const count = (x: F) => stories.filter((s) => x === 'all' ? s.status !== 'rejected' : x === 'new' ? s.status === 'new' : x === 'short' ? s.status === 'shortlist' : x === 'fav' ? s.favorite : s.status === 'rejected').length;

  const list = useMemo(() => stories
    .filter((s) => f === 'all' ? s.status !== 'rejected' : f === 'new' ? s.status === 'new' : f === 'short' ? s.status === 'shortlist' : f === 'fav' ? s.favorite : s.status === 'rejected')
    .filter((s) => !dir || storyDir(s).id === dir)
    .filter((s) => !q || `${s.title} ${s.titleEn ?? ''}`.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => sort === 'score' ? b.score - a.score : sort === 'words' ? b.words - a.words : +new Date(b.date) - +new Date(a.date)),
  [stories, f, dir, sort, q]);

  const tabs: { id: F; label: string }[] = [
    { id: 'all', label: `Все · ${count('all')}` }, { id: 'new', label: `Новые · ${count('new')}` }, { id: 'short', label: `Шортлист · ${count('short')}` },
    { id: 'fav', label: `Избранное · ${count('fav')}` }, { id: 'rej', label: `Отклонённые · ${count('rej')}` },
  ];

  return (
    <Panel className="full stable" flush
      title={<Seg value={f} onChange={setF} options={tabs} />}
      right={<>
        <div className="search" style={{ width: 200 }}><Search size={15} /><input placeholder="Найти в списке" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <Select style={{ width: 210 }} value={dir} onChange={setDir} options={[{ id: '', label: 'Все направления' }, ...directions.map((d) => ({ id: d.id, label: d.name, dot: d.color }))]} />
        <Select style={{ width: 150 }} value={sort} onChange={(v) => setSort(v as typeof sort)} options={[{ id: 'score', label: 'По рейтингу' }, { id: 'date', label: 'По дате' }, { id: 'words', label: 'По длине' }]} />
      </>}>
      <div style={{ padding: '6px 4px' }}>
        <div className="trow head" style={{ gridTemplateColumns: cols }}><span>Оценка</span><span>История</span><span>Направление</span><span>Длина</span><span>Дата</span><span>Статус</span><span /></div>
        {list.map((s) => {
          const d = storyDir(s);
          return (
            <div key={s.id} className="trow" style={{ gridTemplateColumns: cols, padding: '12px 14px' }} onClick={() => openStory(s.id)}>
              <Score v={s.score} small />
              <div style={{ minWidth: 0 }}><div className="b ell">{s.title}</div><div className="xs muted ell" style={{ marginTop: 2 }}>{s.subreddit ? `r/${s.subreddit} · ` : (s.source === 'script' ? 'Готовый сценарий' : 'Своя история')}{s.subreddit ? `▲ ${fmt(s.upvotes)}` : ''}{s.parts.length > 1 ? ` · ${s.parts.length} ${plural(s.parts.length, 'часть', 'части', 'частей')}` : ''}{s.deleted ? ' · удалена автором' : ''}</div></div>
              <span className="row sm dim" style={{ gap: 8 }}><span style={{ width: 8, height: 8, borderRadius: 3, background: d.color, flexShrink: 0 }} /><span className="ell">{d.name}</span></span>
              <span className="sm dim">{fmt(s.words)} сл.</span>
              <span className="sm dim">{s.date ? s.date.slice(5).split('-').reverse().join('.') : '—'}</span>
              <span><Tag tone={storyStatus[s.status][1]}>{storyStatus[s.status][0]}</Tag></span>
              <button className="btn ghost icon" onClick={(e) => { e.stopPropagation(); updateStory(s.id, { favorite: !s.favorite }); }}>
                <Star size={16} fill={s.favorite ? 'var(--amber)' : 'none'} color={s.favorite ? 'var(--amber)' : 'currentColor'} />
              </button>
            </div>
          );
        })}
        {storiesLoaded && !list.length && <div className="muted" style={{ textAlign: 'center', padding: 60 }}>Здесь пока пусто</div>}
      </div>
    </Panel>
  );
}
