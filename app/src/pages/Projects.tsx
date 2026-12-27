import { useState } from 'react';
import { useApp } from '../context';
import { Panel, Seg } from '../components/ui';
import { NewCard, ProjectCard } from '../components/cards';

export default function Projects() {
  const { openProject, newProject, projects } = useApp();
  const work = projects.filter((p) => p.status !== 'done').length;
  const [f, setF] = useState<'all' | 'work' | 'done'>('all');
  const list = projects.filter((p) => f === 'all' || (f === 'done' ? p.status === 'done' : p.status !== 'done'));
  return (
    <Panel className="full" title={<Seg value={f} onChange={setF} options={[{ id: 'all', label: `Все · ${projects.length}` }, { id: 'work', label: `В работе · ${work}` }, { id: 'done', label: `Готовые · ${projects.length - work}` }]} />}>
      <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))' }}>
        {f !== 'done' && <NewCard onClick={() => newProject()} />}
        {list.map((p) => <ProjectCard key={p.id} p={p} onClick={() => openProject(p.id)} />)}
      </div>
    </Panel>
  );
}
