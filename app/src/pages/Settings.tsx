import { useApp } from '../context';
import { useEffect, useState, type ReactNode } from 'react';
import { KeyRound } from 'lucide-react';
import { api } from '../api/client';
import { useApi } from '../api/hooks';
import type { Connection, Direction, Settings as S } from '../api/types';
import { Panel, Seg, Tag, Toggle, toast, Select, plural } from '../components/ui';
import FlowAccounts from './FlowAccounts';
import KeysModal, { type KeyService } from './KeysModal';
import DirectionModal from './DirectionModal';
import { useLangs } from './Voices';
import { LANGS, type Lang } from '../i18n';
import { applyUi } from '../ui-prefs';

type T = 'services' | 'flow' | 'ai' | 'search' | 'video' | 'ui' | 'storage';

// Быстрый ИИ: любой OpenAI-совместимый сервис
const providers = [
  { id: 'https://openrouter.ai/api/v1', label: 'OpenRouter', model: 'google/gemini-2.5-flash-lite' },
  { id: 'https://generativelanguage.googleapis.com/v1beta/openai', label: 'Google Gemini', model: 'gemini-2.5-flash-lite' },
  { id: 'https://api.groq.com/openai/v1', label: 'Groq', model: 'llama-3.1-8b-instant' },
  { id: 'http://127.0.0.1:11434/v1', label: 'Локально (Ollama)', model: 'qwen2.5:7b' },
];

function Row({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="srow">
      <div className="grow" style={{ minWidth: 0 }}><div className="lbl">{label}</div>{hint && <div className="hint">{hint}</div>}</div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexShrink: 0 }}>{children}</div>
    </div>
  );
}

const gb = (b: number) => (b / 1024 ** 3).toLocaleString('ru-RU', { maximumFractionDigits: 1, minimumFractionDigits: 1 }) + ' ГБ';

export default function Settings() {
  const langs = useLangs();
  const { openSetup, reloadDirections, pageTab } = useApp();
  const [t, setT] = useState<T>((pageTab as T | undefined) ?? 'services');
  useEffect(() => { if (pageTab) setT(pageTab as T); }, [pageTab]);
  const [keys, setKeys] = useState<KeyService | null>(null);
  const [edit, setEdit] = useState<Direction | 'new' | null>(null);
  const conns = useApi<Connection[]>(t === 'services' ? '/api/connections' : null, [t]);
  const st = useApi<S>('/api/settings');
  const dirs = useApi<Direction[]>(t === 'search' ? '/api/directions' : null, [t]);
  const storage = useApi<{ dir: string; bytes: number }>(t === 'storage' ? '/api/storage' : null, [t]);
  // на чём рендерит этот компьютер — программа подстраивается сама (ядра, память, видеокарта)
  const rp = useApi<{ device: string; encoder: string; gpu: boolean; gpuAvailable: boolean; cores: number; freeRamGb: number; workers: number }>(t === 'video' ? '/api/render/profile' : null, [t, st.data?.render_device, st.data?.render_threads]);
  const s = st.data;
  const w = { width: 300, height: 40 };

  const put = async (patch: Partial<S>) => {
    if (s) st.setData({ ...s, ...patch });
    try { st.setData(await api<S>('/api/settings', { method: 'PUT', json: patch })); } catch (e) { toast((e as Error).message); st.reload(); }
  };
  const toggleDir = async (d: Direction, on: boolean) => {
    dirs.setData((dirs.data ?? []).map((x) => (x.id === d.id ? { ...x, enabled: on } : x)));
    try { await api(`/api/directions/${d.id}`, { method: 'PATCH', json: { enabled: on } }); }
    catch (e) { toast((e as Error).message); dirs.reload(); }
    reloadDirections();
  };
  const dirsSaved = () => { dirs.reload(); reloadDirections(); };
  const act = (c: Connection) => {
    if (c.action === 'accounts') return setT('flow');
    if (c.action === 'keys') return setKeys(c.id as KeyService);
    if (c.action === 'install') return toast(c.id === 'codex' ? 'Установка: npm install -g @openai/codex' : `Установите ${c.name}`);
    toast(`Проверяю: ${c.name}`); conns.reload();
  };
  const prov = providers.find((p) => p.id === s?.cheap_ai_base_url) ?? providers[0];
  const [customPick, setCustom] = useState(false);
  const custom = customPick || (!!s && !providers.some((p) => p.id === s.cheap_ai_base_url));

  return (
    <>
      <Panel className="full" title={<div style={{ overflowX: 'auto', maxWidth: '100%' }}><Seg value={t} onChange={setT} options={[{ id: 'services', label: 'Подключения' }, { id: 'flow', label: 'Google Flow' }, { id: 'ai', label: 'Искусственный интеллект' }, { id: 'search', label: 'Направления поиска' }, { id: 'video', label: 'Видео' }, { id: 'ui', label: 'Интерфейс' }, { id: 'storage', label: 'Данные' }]} /></div>}>
        <div style={{ padding: '0 10px', height: t === 'flow' ? '100%' : undefined }}>
          {t === 'services' && <Row label="Проверка готовности">
            <button className="btn primary" style={{ width: 140, height: 40 }} onClick={openSetup}>Открыть</button></Row>}
          {t === 'services' && (conns.data ?? []).map((c) => (
            <Row key={c.id} label={c.name} hint={c.detail}>
              {c.status === 'ok' ? <Tag tone="green" dot>Подключено</Tag> : c.status === 'warn' ? <Tag tone="amber" dot>Внимание</Tag> : <Tag>{c.detail.startsWith('Необязательно') ? 'Не настроено' : 'Не подключено'}</Tag>}
              <button className="btn" style={{ width: 140, height: 40 }} onClick={() => act(c)}>
                {c.id === 'reddit' ? 'Свои ключи' : { accounts: 'Аккаунты', keys: 'Ключи', install: 'Установить', check: 'Проверить' }[c.action]}
              </button>
            </Row>
          ))}
          {t === 'services' && !conns.data && <Row label={conns.error ?? 'Проверяю подключения…'}><span /></Row>}
          {t === 'flow' && <FlowAccounts />}
          {t === 'ai' && s && <>
            <Row label="Главный агент"><Seg value={s.agent} onChange={(v) => put({ agent: v, agent_model: v === 'claude' ? 'opus' : 'default' })} options={[{ id: 'claude', label: 'Claude' }, { id: 'codex', label: 'Codex' }]} /></Row>
            <Row label="Модель">
              <Select key={s.agent} style={w} value={s.agent_model} onChange={(v) => put({ agent_model: v })}
                options={s.agent === 'claude' ? [{ id: 'opus', label: 'Claude Opus' }, { id: 'sonnet', label: 'Claude Sonnet' }] : [{ id: 'default', label: 'Как в настройках Codex' }]} />
            </Row>
            <Row label="Язык канала"><Select style={w} value={s.channel_language} onChange={(v) => put({ channel_language: v as S['channel_language'] })} options={langs} /></Row>
            <Row label="Переносить место действия в страну языка"><Toggle on={s.localize} onChange={(v) => put({ localize: v })} /></Row>
            <Row label="ИИ оценивает за поиск">
              <Select style={w} value={String(s.ai_score_top)} onChange={(v) => put({ ai_score_top: Number(v) })}
                options={[5, 10, 20, 50].map((n) => ({ id: String(n), label: `${n} лучших историй` }))} />
            </Row>
            <Row label="Быстрые задачи"><Seg value={s.fast_engine} onChange={(v) => put({ fast_engine: v })} options={[{ id: 'agent', label: s.agent === 'claude' ? 'Claude' : 'Codex' }, { id: 'api', label: 'Дополнительный ИИ' }]} /></Row>
            <div className="sep" style={{ margin: '10px 0' }} />
            <Row label="Дополнительный ИИ">
              <Select style={w} value={custom ? 'custom' : prov.id} onChange={(v) => v === 'custom' ? setCustom(true) : (setCustom(false), put({ cheap_ai_base_url: v, cheap_ai_model: providers.find((p) => p.id === v)!.model }))} options={[...providers, { id: 'custom', label: 'Свой адрес API' }]} />
            </Row>
            {custom && <Row label="Адрес API"><input key={s.cheap_ai_base_url} className="input mono" style={w} defaultValue={s.cheap_ai_base_url} placeholder="https://…/v1" onBlur={(e) => /^https?:\/\//.test(e.target.value.trim()) && e.target.value.trim() !== s.cheap_ai_base_url && put({ cheap_ai_base_url: e.target.value.trim() })} /></Row>}
            <Row label="Модель"><input key={s.cheap_ai_model} className="input mono" style={w} defaultValue={s.cheap_ai_model} onBlur={(e) => e.target.value.trim() && e.target.value !== s.cheap_ai_model && put({ cheap_ai_model: e.target.value.trim() })} /></Row>
            <Row label="Ключ"><button className="btn" style={w} onClick={() => setKeys('cheap_ai')}><KeyRound size={15} />Изменить ключ</button></Row>
            <Row label={`Подменять ${s.agent === 'claude' ? 'Claude' : 'Codex'}, если он недоступен`}><Toggle on={s.api_reserve} onChange={(v) => put({ api_reserve: v })} /></Row>
          </>}
          {t === 'search' && <>
            {(dirs.data ?? []).map((d) => (
              <Row key={d.id} label={d.name} hint={d.subreddits.map((x) => 'r/' + x).join(', ') + (d.keywords.length ? ' · ' + d.keywords.join(', ') : '')}>
                <span className="sm muted">{d.found} {plural(d.found, 'история', 'истории', 'историй')}</span>
                <button className="btn" style={{ height: 40 }} onClick={() => setEdit(d)}>Изменить</button>
                <Toggle on={d.enabled} onChange={(v) => toggleDir(d, v)} />
              </Row>
            ))}
            <Row label="Новое направление"><button className="btn primary" style={{ width: 140, height: 40 }} onClick={() => setEdit('new')}>Создать</button></Row>
          </>}
          {t === 'video' && s && <>
            <Row label="Длительность по умолчанию"><Select style={w} value={({ '18-22': '20', '10-12': '12' } as Record<string, string>)[s.video_length] ?? s.video_length} onChange={(v) => put({ video_length: v })} options={[{ id: '12', label: '≈ 12 минут' }, { id: '20', label: '≈ 20 минут' }, { id: '40', label: '≈ 40 минут' }, { id: '60', label: '≈ 1 час' }]} /></Row>
            <Row label="Проверить сценарий"><Toggle on={s.review_script} onChange={(v) => put({ review_script: v })} /></Row>
            <Row label="Проверить перед монтажом"><Toggle on={s.review_export} onChange={(v) => put({ review_export: v })} /></Row>
            <Row label="Рендер"><Select style={w} value={s.render_device ?? 'auto'} onChange={(v) => put({ render_device: v })}
              options={[{ id: 'auto', label: 'Авто — видеокарта, если есть' }, { id: 'gpu', label: 'Видеокарта' }, { id: 'cpu', label: 'Процессор' }]} /></Row>
            <Row label="Сцен одновременно"><Select style={w} value={String(s.render_threads ?? 0)} onChange={(v) => put({ render_threads: Number(v) })}
              options={[{ id: '0', label: 'Авто — под этот компьютер' }, ...[1, 2, 3, 4, 6, 8].map((n) => ({ id: String(n), label: String(n) }))]} /></Row>
            <Row label="Этот компьютер"><span className="sm" style={{ ...w, display: 'flex', alignItems: 'center' }}>
              {rp.data ? `${rp.data.encoder} · ${rp.data.cores} ядер · ${String(rp.data.freeRamGb).replace('.', ',')} ГБ свободно · ${rp.data.workers} ${plural(rp.data.workers, 'сцена', 'сцены', 'сцен')} одновременно` : '…'}</span></Row>
            <Row label="Не давать компьютеру засыпать"><Toggle on={s.keep_awake} onChange={(v) => put({ keep_awake: v })} /></Row>
            <Row label="Улучшать картинки (Upscayl)">
              <Toggle on={s.upscale_images ?? true} onChange={(v) => put({ upscale_images: v })} /></Row>
            <Row label="Модель улучшения"><Select style={w} value={s.upscale_model ?? 'realesrgan-x4plus'} onChange={(v) => put({ upscale_model: v })}
              options={[{ id: 'realesrgan-x4plus', label: 'Real-ESRGAN — лучше всего' }, { id: 'realesrgan-x4fast', label: 'Real-ESRGAN fast — быстрее' }]} /></Row>
          </>}
          {t === 'ui' && s && <>
            <Row label="Язык интерфейса"><Select style={w} value={s.ui_language ?? 'ru'} onChange={(v) => { applyUi(v as Lang, s.ui_theme ?? 'dark'); put({ ui_language: v as Lang }); }}
              options={LANGS.map((l) => ({ id: l.id, label: l.label }))} notr /></Row>
            <Row label="Тема"><Seg value={s.ui_theme ?? 'dark'} onChange={(v) => { applyUi(s.ui_language ?? 'ru', v); put({ ui_theme: v }); }}
              options={[{ id: 'dark', label: 'Тёмная' }, { id: 'light', label: 'Светлая' }]} /></Row>
          </>}
          {t === 'storage' && s && <>
            <Row label="Папка данных">
              <input className="input mono" readOnly value={storage.data?.dir ?? ''} style={{ ...w, width: 380 }} />
              <button className="btn" style={{ height: 40 }} onClick={() => api('/api/storage/open', { method: 'POST' }).catch((e) => toast(e.message))}>Открыть</button>
              <button className="btn" style={{ height: 40 }} onClick={async () => {
                try {
                  const r = await api<{ changed: boolean; dir?: string }>('/api/storage/choose', { method: 'POST' });
                  if (r.changed) toast(`Данные скопированы в ${r.dir}. Перезапустите программу — она начнёт работать с новой папкой`);
                } catch (e) { toast((e as Error).message); }
              }}>Выбрать другую…</button>
            </Row>
            <Row label="Занято на диске"><b style={{ fontSize: 15 }}>{storage.data ? gb(storage.data.bytes) : '…'}</b></Row>
          </>}
        </div>
      </Panel>
      {keys && <KeysModal service={keys} onClose={() => { setKeys(null); conns.reload(); }} />}
      {edit && <DirectionModal dir={edit === 'new' ? null : edit} onClose={() => setEdit(null)} onSaved={dirsSaved} />}
    </>
  );
}
