import { fileUrl } from '../api/client';
import { useApi } from '../api/hooks';
import { ArrowRight, BookOpen, Film, Layers, Radar, Plus } from 'lucide-react';
import { useApp } from '../context';
import { projectStatus, projectSteps, stageMark } from '../data/projects';
import { Shot, Tag, fmt, plural } from '../components/ui';
import { NewCard, ProjectCard, StoryCard } from '../components/cards';


export default function Home() {
  const { go, stories, openStory, openProject, newProject, updateStory, projects, setSearch } = useApp();
  const work = projects.filter((p) => p.status !== 'done').length;
  const stats = [
    { v: fmt(stories.length), l: 'Найдено историй', ic: <Radar size={20} />, c: '#8b6cff' },
    { v: fmt(stories.filter((s) => s.score >= 70 && s.status !== 'rejected').length), l: 'Подходят для видео', ic: <BookOpen size={20} />, c: 'var(--green)' },
    { v: fmt(work), l: plural(work, 'Проект в работе', 'Проекта в работе', 'Проектов в работе'), ic: <Layers size={20} />, c: 'var(--cyan)' },
    { v: fmt(projects.filter((p) => p.status === 'done').length), l: 'Готовых видео', ic: <Film size={20} />, c: '#ff5ca8' },
  ];
  // главный блок: что ждёт вас или идёт; если ничего — последний проект (готовый ролик)
  const cur = projects.find((p) => p.status === 'review') ?? projects.find((p) => p.status === 'failed') ?? projects.find((p) => p.status !== 'done') ?? projects[0];
  const rest = projects.slice(0, 3); // все проекты, включая тот, что в верхнем блоке
  const used = new Set(projects.map((p) => p.storyId)); // истории, по которым уже есть проект, здесь не повторяем
  const styles = useApi<{ image: string | null }[]>('/api/resources/styles');
  const sample = styles.data?.find((x) => x.image)?.image ?? null;
  const fresh = stories.filter((s) => !used.has(s.id) && s.status !== 'rejected' && s.status !== 'produced').sort((a, b) => b.score - a.score).slice(0, 4);

  return (
    <div className="full layout home" style={{ gridTemplateRows: 'auto auto auto minmax(0,1fr) auto minmax(0,1fr)' }}>
      <section className="panel glow hero" style={{ padding: 18 }}>
        <div className="row" style={{ position: 'relative', gap: 18 }}>
          {cur ? <>
            <Cover rel={cur.cover} hue={cur.hue} />
            <div className="grow" style={{ minWidth: 0 }}>
              <Tag tone={projectStatus[cur.status][1]} dot>{projectStatus[cur.status][0]}</Tag>
              <div style={{ fontSize: 17, fontWeight: 700, marginTop: 8 }} className="ell">{cur.title}</div>
              <div className="dim sm ell" style={{ marginTop: 3 }}>{cur.note}{cur.scriptWords ? ` · ${fmt(cur.scriptWords)} слов` : ''}{cur.duration ? ` · ${cur.duration}` : cur.scriptWords ? ` · ≈ ${Math.round(cur.scriptWords / 130)} мин` : ''}</div>
            </div>
            <div className="row" style={{ gap: 6, width: '30%', minWidth: 340 }}>
              {projectSteps.map((s, i) => (
                <div key={s} className="col" style={{ flex: 1, gap: 6 }}>
                  <div className="steps-mini"><i className={stageMark(cur, i)} /></div>
                  <span className="xs muted">{s}</span>
                </div>
              ))}
            </div>
            <button className="btn primary" onClick={() => openProject(cur.id)}>{cur.status === 'done' ? 'Открыть ролик' : 'Продолжить'} <ArrowRight size={16} /></button>
          </> : <>
            <Cover rel={sample} hue={260} />
            <div className="grow" style={{ minWidth: 0 }}>
              <div style={{ fontSize: 17, fontWeight: 700 }}>Проектов пока нет</div>
            </div>
          </>}
        </div>
      </section>

      <div className="grid g4">
        {stats.map((s) => (
          <div key={s.l} className="stat-card">
            <div className="ic" style={{ background: `linear-gradient(135deg, ${s.c}55, ${s.c}12)`, color: s.c, boxShadow: `0 8px 24px -10px ${s.c}` }}>{s.ic}</div>
            <div><div className="v">{s.v}</div><div className="l">{s.l}</div></div>
          </div>
        ))}
      </div>

      <div className="sec-h"><h2>Проекты</h2><div className="right"><button className="btn ghost" onClick={() => go('projects')}>Все проекты <ArrowRight size={15} /></button></div></div>
      {rest.length ? <div className="grid g4 fit">
        {rest.map((p) => <ProjectCard key={p.id} p={p} fill onClick={() => openProject(p.id)} />)}
        <NewCard onClick={() => newProject()} />
      </div> : <EmptyBlock><button className="empty-act" onClick={() => newProject()}><span className="plus"><Plus size={22} /></span>Новый проект</button></EmptyBlock>}

      <div className="sec-h"><h2>Новые истории</h2><span className="meta">ещё без проекта</span><div className="right"><button className="btn ghost" onClick={() => go('stories')}>Все истории <ArrowRight size={15} /></button></div></div>
      {fresh.length ? <div className="grid g4 fit">
        {fresh.map((s) => <StoryCard key={s.id} s={s} summary onClick={() => { go('stories'); openStory(s.id); }} onFav={() => updateStory(s.id, { favorite: !s.favorite })} />)}
      </div> : <EmptyBlock><button className="empty-act" onClick={() => { go('stories'); setSearch(true); }}><span className="plus"><Radar size={22} /></span>Поиск историй</button></EmptyBlock>}
    </div>
  );
}

/** Пустой раздел: на всю ширину ряда, по центру — одна крупная кнопка действия, без лишнего текста. */
function EmptyBlock({ children }: { children: React.ReactNode }) {
  return <div className="panel" style={{ display: 'grid', placeItems: 'center', minHeight: 180, borderStyle: 'dashed', background: 'rgba(139,108,255,.03)' }}>{children}</div>;
}

/** Обложка проекта в шапке: своя картинка проекта или, пока проектов нет, образец стиля. */
function Cover({ rel, hue }: { rel?: string | null; hue: number }) {
  const src = fileUrl(rel);
  return src ? <div className="shot" style={{ width: 138, height: 78, flexShrink: 0, backgroundImage: `url("${src}")`, backgroundSize: 'cover', backgroundPosition: 'center' }} />
    : <Shot hue={hue} h={78} style={{ width: 138 }} />;
}
