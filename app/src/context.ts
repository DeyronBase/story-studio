import { createContext, useContext } from 'react';
import type { Story } from './data/story';
import type { Direction } from './api/types';
import type { Project } from './data/projects';

export type PageId = 'home' | 'stories' | 'projects' | 'queue' | 'resources' | 'settings';
export type StepId = 'script' | 'cast' | 'scenes' | 'voice' | 'video';
export type ResTab = 'hosts' | 'voices' | 'styles';

/** Что открыто поверх раздела: страница истории, проекта или мастер нового проекта */
export type Detail = { kind: 'story'; id: string } | { kind: 'project'; id: string } | { kind: 'new'; storyId?: string } | null;

export interface Ctx {
  page: PageId;
  detail: Detail;
  /** tab — вкладка раздела, на которой его открыть (например, «Направления поиска» в настройках) */
  go: (p: PageId, tab?: string) => void;
  pageTab?: string;
  openStory: (id: string) => void;
  openProject: (id: string, step?: StepId) => void;
  newProject: (storyId?: string) => void;
  back: () => void;
  search: boolean;
  setSearch: (v: boolean) => void;
  step: StepId;
  setStep: (s: StepId) => void;
  stories: Story[];
  storiesLoaded: boolean;
  reloadStories: () => Promise<void>;
  updateStory: (id: string, patch: Partial<Story>) => void;
  directions: Direction[];
  projects: Project[];
  reloadProjects: () => Promise<void>;
  reloadDirections: () => void;
  /** Вкладка «Ресурсов» — от неё зависит кнопка «Добавить…» в верхней панели */
  resTab: ResTab;
  setResTab: (t: ResTab) => void;
  /** Растёт, когда что-то добавили в ресурсы, — списки перечитываются */
  resVersion: number;
  /** Открыть мастер настройки (первый запуск, или из «Настроек») */
  openSetup: () => void;
}
export const AppCtx = createContext<Ctx>(null!);
export const useApp = () => useContext(AppCtx);

const none = { id: '', name: 'Без направления', color: '#6b7280' };
/** Направление истории (цвет и название) */
export const dirOf = (dirs: Direction[], s: Story) => dirs.find((d) => d.id === s.directionId) ?? { ...none, name: s.category || none.name };
