import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Home as HomeIcon, BookOpen, Clapperboard, ListOrdered, Shapes, Settings as Cog, Sparkles, Radar, Plus, ChevronRight, Trash2, Eraser } from 'lucide-react';
import type { Story } from './data/story';
import type { Direction, Settings as AppSettings } from './api/types';
import { applyUi } from './ui-prefs';
import { api } from './api/client';
import { fromServer, isBusy, type Project } from './data/projects';
import { AppCtx, type Ctx, type Detail, type PageId, type StepId, type ResTab } from './context';
import { AskHost, ToastHost, ask, toast } from './components/ui';
import Home from './pages/Home';
import Stories from './pages/Stories';
import StoryView from './pages/StoryView';
import Projects from './pages/Projects';
import ProjectView from './pages/ProjectView';
import NewProject from './pages/NewProject';
import Queue from './pages/Queue';
import Resources from './pages/Resources';
import Settings from './pages/Settings';
import SearchModal from './pages/SearchModal';
import Limits from './components/Limits';
import ImportModal from './pages/ImportModal';
import { VoiceModal } from './pages/Voices';
import HostModal from './pages/HostModal';
import StyleModal from './pages/StyleModal';
import SetupModal from './pages/SetupModal';
import { ZoomProvider } from './components/Zoom';

const nav: { id: PageId; label: string; icon: ReactNode; pill?: string }[] = [
  { id: 'home', label: 'Главная', icon: <HomeIcon size={18} /> },
  { id: 'stories', label: 'Истории', icon: <BookOpen size={18} /> },
  { id: 'projects', label: 'Проекты', icon: <Clapperboard size={18} /> },
  { id: 'queue', label: 'Очередь', icon: <ListOrdered size={18} /> },
  { id: 'resources', label: 'Ресурсы', icon: <Shapes size={18} /> },
  { id: 'settings', label: 'Настройки', icon: <Cog size={18} /> },
];
const pageTitle: Record<PageId, string> = { home: 'Главная', stories: 'Истории', projects: 'Проекты', queue: 'Очередь', resources: 'Ресурсы', settings: 'Настройки' };

export default function App() {
  const [page, setPage] = useState<PageId>('home');
  const [detail, setDetail] = useState<Detail>(null);
  const [step, setStep] = useState<StepId>('script');
  const [stories, setStories] = useState<Story[]>([]);
  const [storiesLoaded, setLoaded] = useState(false);
  const [directions, setDirections] = useState<Direction[]>([]);
  const reloadStories = useCallback(async () => {
    try {
      const l = await api<(Omit<Story, 'score'> & { score: number | null; titleRu?: string })[]>('/api/stories');
      // русский заголовок — основной, оригинальный остаётся в карточке истории
      setStories(l.map((x) => ({ ...x, title: x.titleRu || x.title, titleEn: x.title, score: x.score ?? 0 })));
      setLoaded(true);
    } catch (e) { toast((e as Error).message); }
  }, []);
  const [projects, setProjects] = useState<Project[]>([]);
  const reloadProjects = useCallback(async () => {
    try { setProjects((await api<Parameters<typeof fromServer>[0][]>('/api/projects')).map(fromServer)); } catch { /* сервер ещё не поднялся */ }
  }, []);
  useEffect(() => { reloadProjects(); }, [reloadProjects]);
  const active = projects.some(isBusy);
  // работа может начаться не с этого экрана (очередь, цепочка) — список обновляется всегда, чаще пока что-то идёт
  useEffect(() => { const t = setInterval(reloadProjects, active ? 3000 : 10000); return () => clearInterval(t); }, [active, reloadProjects]);
  useEffect(() => { const f = () => reloadProjects(); window.addEventListener('focus', f); return () => window.removeEventListener('focus', f); }, [reloadProjects]);
  const reloadDirections = useCallback(() => { api<Direction[]>('/api/directions').then(setDirections).catch(() => {}); }, []);
  useEffect(() => { reloadStories(); reloadDirections(); }, [reloadStories, reloadDirections]);
  useEffect(() => {  // язык и тема — как сохранено на сервере (localStorage мог быть пуст или устареть)
    api<AppSettings>('/api/settings').then((s) => applyUi(s.ui_language ?? 'ru', s.ui_theme ?? 'dark')).catch(() => {});
  }, []);
  const updateStory = (id: string, patch: Partial<Story>) => {
    setStories((l) => l.map((x) => (x.id === id ? { ...x, ...patch } : x)));
    const body: Record<string, unknown> = {};
    if (patch.status && ['new', 'shortlist', 'rejected'].includes(patch.status)) body.status = patch.status;
    if (patch.favorite !== undefined) body.favorite = patch.favorite;
    if (patch.rejectReason !== undefined) body.rejectReason = patch.rejectReason;
    if (Object.keys(body).length) api(`/api/stories/${id}`, { method: 'PATCH', json: body }).catch((e) => { toast(e.message); reloadStories(); });
  };
  const [search, setSearch] = useState(false);
  const [pageTab, setPageTab] = useState<string | undefined>(undefined);
  const [importing, setImporting] = useState(false);
  const [resTab, setResTab] = useState<ResTab>('hosts');
  const [resVersion, setResVersion] = useState(0);
  const [adding, setAdding] = useState<'voice' | 'host' | 'style' | null>(null);
  // мастер первого запуска: открывается сам, пока не готово обязательное (и пользователь не нажал «Позже»)
  const [setupOpen, setSetupOpen] = useState(false);
  useEffect(() => {
    api<{ ready: boolean; dismissed: boolean }>('/api/setup').then((st) => { if (!st.ready && !st.dismissed) setSetupOpen(true); }).catch(() => {});
  }, []);

  const ctx: Ctx = {
    resTab, setResTab, resVersion, openSetup: () => setSetupOpen(true),
    page, detail, step, setStep, stories, storiesLoaded, reloadStories, directions, reloadDirections, projects, reloadProjects, search, setSearch, updateStory,
    pageTab,
    go: (p, tab) => { setPage(p); setDetail(null); setPageTab(tab); },
    openStory: (id) => setDetail({ kind: 'story', id }),
    // готовый проект открывается на ролике, остальные — на сценарии
    openProject: (id, s) => { setPage('projects'); setDetail({ kind: 'project', id }); setStep(s ?? (projects.find((p) => p.id === id)?.status === 'done' ? 'video' : 'script')); },
    newProject: (storyId) => setDetail({ kind: 'new', storyId }),
    back: () => setDetail(null),
  };

  const actions: Record<PageId, ReactNode> = {
    home: null,
    stories: <><button className="btn" onClick={() => setImporting(true)}><Plus size={16} />Своя история</button><button className="btn primary" onClick={() => setSearch(true)}><Radar size={16} />Поиск историй</button></>,
    projects: null,
    queue: <button className="btn" onClick={async () => {
      try { const r = await api<{ removed: number }>('/api/jobs/clear', { method: 'POST' }); toast(`Убрано заданий: ${r.removed}`); setResVersion((v) => v + 1); }
      catch (e) { toast((e as Error).message); }
    }}><Eraser size={16} />Очистить завершённые</button>,
    resources: resTab === 'voices' ? <button className="btn primary" onClick={() => setAdding('voice')}><Plus size={16} />Добавить голос</button>
      : resTab === 'hosts' ? <button className="btn primary" onClick={() => setAdding('host')}><Plus size={16} />Добавить ведущего</button>
      : <button className="btn primary" onClick={() => setAdding('style')}><Plus size={16} />Добавить стиль</button>,
    settings: null,
  };

  let title: ReactNode = <h1>{pageTitle[page]}</h1>;
  let act: ReactNode = actions[page];
  let body: ReactNode;
  if (detail) {
    const name = detail.kind === 'story' ? stories.find((s) => s.id === detail.id)?.title
      : detail.kind === 'project' ? projects.find((p) => p.id === detail.id)?.title : 'Новый проект';
    title = <div className="crumb"><span className="prev" onClick={ctx.back}>{pageTitle[page]}</span><ChevronRight size={18} className="muted" /><h1>{name}</h1></div>;
    act = detail.kind === 'project' ? <button className="btn ghost" onClick={async () => {
      if (!await ask('Удалить проект? Сценарий, план и картинки уйдут в корзину папки данных, история снова станет новой.', { ok: 'Удалить', danger: true })) return;
      try { await api(`/api/projects/${detail.id}`, { method: 'DELETE' }); toast('Проект удалён'); ctx.back(); reloadProjects(); reloadStories(); }
      catch (e) { toast((e as Error).message); }
    }}><Trash2 size={16} />Удалить проект</button> : null;
    body = detail.kind === 'story' ? <StoryView key={detail.id} id={detail.id} /> : detail.kind === 'project' ? <ProjectView key={detail.id} id={detail.id} /> : <NewProject storyId={detail.storyId} />;
  } else {
    const Page = { home: Home, stories: Stories, projects: Projects, queue: Queue, resources: Resources, settings: Settings }[page];
    body = <Page key={page} />;
  }

  return (
    <AppCtx.Provider value={ctx}><ZoomProvider>
      <div className="bg-glow" />
      <div className="shell">
        <aside className="sidebar">
          <div className="brand">
            <div className="logo"><Sparkles size={17} color="#fff" /></div>
            <div><b>Story Studio</b><span>студия историй</span></div>
          </div>
          <nav className="nav">
            {nav.map((n) => (
              <button key={n.id} className={`nav-item ${page === n.id ? 'active' : ''}`} onClick={() => ctx.go(n.id)}>
                {n.icon}{n.label}{n.pill && <span className="pill">{n.pill}</span>}
              </button>
            ))}
          </nav>
          <Limits />
        </aside>
        <main className="main">
          <header className="topbar">
            {title}
            <div className="actions">{act}</div>
          </header>
          <div className="view">{body}</div>
        </main>
      </div>
      {search && <SearchModal />}
      {importing && <ImportModal onClose={() => setImporting(false)} />}
      {adding === 'voice' && <VoiceModal onClose={() => setAdding(null)} onAdded={() => setResVersion((v) => v + 1)} />}
      {adding === 'host' && <HostModal onClose={() => setAdding(null)} onAdded={() => setResVersion((v) => v + 1)} />}
      {setupOpen && <SetupModal onClose={() => { setSetupOpen(false); setResVersion((v) => v + 1); }} />}
      {adding === 'style' && <StyleModal onClose={() => setAdding(null)} onAdded={() => setResVersion((v) => v + 1)} />}
      <AskHost />
      <ToastHost />
    </ZoomProvider></AppCtx.Provider>
  );
}
