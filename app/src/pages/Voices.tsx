import { useEffect, useState } from 'react';
import { Play, Square, Plus, Check, Loader2, Search, Star, Mic } from 'lucide-react';
import { api } from '../api/client';
import { useApi } from '../api/hooks';
import type { Settings } from '../api/types';
import { Modal, Select, Tag, toast, usePlayer } from '../components/ui';
import { useApp } from '../context';

interface Mine { id: string; name: string; voiceId: string; model: string; preview: string; gender: string; age: string }
interface CatVoice { voiceId: string; name: string; description: string; gender: string; age: string; accent: string; preview: string;
  native: boolean; top: boolean; usageYear: number; added: number; useCase: string }

const big = (n: number) => n >= 1e9 ? `${(n / 1e9).toFixed(1).replace('.', ',')} млрд` : n >= 1e6 ? `${Math.round(n / 1e6)} млн` : n >= 1e3 ? `${Math.round(n / 1e3)} тыс.` : String(n);

const AGE: Record<string, string> = { young: 'молодой', middle_aged: 'средний возраст', old: 'пожилой' };
const SEX: Record<string, string> = { male: 'мужской', female: 'женский', neutral: 'нейтральный' };

const LANGS = [{ id: 'ru', label: 'Русский' }, { id: 'uk', label: 'Українська' }, { id: 'en', label: 'English' }];
/** Языки роликов — с сервера (prompts.LANGS), пока грузятся — основные три */
export function useLangs(): { id: string; label: string }[] {
  const l = useApi<{ id: string; label: string }[]>('/api/languages');
  return l.data?.length ? l.data : LANGS;
}

/** Окно «Добавить голос»: каталог ElevenLabs через Lumean, по умолчанию — на языке канала. */
export function VoiceModal({ onClose, onAdded, language: initLang }: { onClose: () => void; onAdded: () => void; language?: string }) {
  const langs = useLangs();
  const [gender, setGender] = useState('');
  const [age, setAge] = useState('');
  const [q, setQ] = useState('');
  const [search, setSearch] = useState('');
  const st = useApi<Settings>('/api/settings');
  const saved = localStorage.getItem('voicesLang');
  const [lang, setLang] = useState(initLang ?? (saved && saved !== 'all' ? saved : ''));
  const [narr, setNarr] = useState(true);
  const language = lang || st.data?.channel_language || 'ru';
  const my = useApi<{ items: Mine[] }>(`/api/voices?language=${language}`, [language]);
  const mine = new Set(my.data?.items.map((v) => v.voiceId) ?? []);
  const [adding, setAdding] = useState<string | null>(null);
  const cat = useApi<{ items: CatVoice[]; hasMore: boolean }>(st.data ? `/api/voices/catalog?gender=${gender}&age=${age}&language=${language}&narration=${narr}&search=${encodeURIComponent(search)}` : null, [gender, age, search, language, narr, st.data]);
  const p = usePlayer();
  const [byId, setById] = useState('');
  const [found, setFound] = useState<CatVoice | null>(null);
  const lookup = async () => {
    try { setFound(await api<CatVoice>(`/api/voices/lookup/${encodeURIComponent(byId.trim())}`)); }
    catch (e) { setFound(null); toast((e as Error).message); }
  };
  const add = async (v: CatVoice) => {
    setAdding(v.voiceId);
    try { await api('/api/voices', { method: 'POST', json: { voiceId: v.voiceId, name: v.name, language } }); toast(`Голос «${v.name.split(' - ')[0]}» добавлен`); onAdded(); my.reload(); }
    catch (e) { toast((e as Error).message); } finally { setAdding(null); }
  };
  return (
    <Modal title="Добавить голос" extra={<span className="sm muted">каталог ElevenLabs</span>} width={980} style={{ height: 'min(820px, 92vh)', display: 'flex', flexDirection: 'column' }} onClose={onClose}>
      <div className="col" style={{ gap: 10, padding: '14px 24px 12px' }}>
        <div className="row" style={{ gap: 8 }}>
          <div className="row input" style={{ flex: 1, minWidth: 0, gap: 8 }}><Search size={15} className="muted" style={{ flexShrink: 0 }} />
            <input style={{ background: 'none', border: 0, outline: 0, color: 'inherit', flex: 1, minWidth: 0 }} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && setSearch(q)} onBlur={() => setSearch(q)} placeholder="Поиск: рассказчик, тёплый…" /></div>
          <Select style={{ width: 130 }} value={gender} onChange={setGender} options={[{ id: '', label: 'Любой пол' }, { id: 'male', label: 'Мужские' }, { id: 'female', label: 'Женские' }]} />
          <Select style={{ width: 150 }} value={age} onChange={setAge} options={[{ id: '', label: 'Любой возраст' }, { id: 'young', label: 'Молодой' }, { id: 'middle_aged', label: 'Средний' }, { id: 'old', label: 'Пожилой' }]} />
          <Select style={{ width: 140 }} value={language} onChange={setLang} options={langs} />
          <Select style={{ width: 160 }} value={narr ? 'n' : 'a'} onChange={(v) => setNarr(v === 'n')} options={[{ id: 'n', label: 'Для историй' }, { id: 'a', label: 'Все голоса' }]} />
        </div>
        <div className="row" style={{ gap: 8 }}>
          <input className="input mono" style={{ flex: 1 }} value={byId} onChange={(e) => setById(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && byId.trim() && lookup()} placeholder="ID голоса ElevenLabs — если его нет в каталоге" />
          <button className="btn" disabled={!byId.trim()} onClick={lookup}><Search size={14} />Найти по ID</button>
        </div>
      </div>
      <div style={{ padding: '0 24px 18px', overflow: 'auto', minHeight: 0, flex: 1 }}>
        {!cat.data && !found && <div className="row sm muted" style={{ gap: 8 }}><Loader2 size={15} className="spin" />Загружаю каталог</div>}
        {cat.error && <div className="sm" style={{ color: 'var(--red)' }}>{cat.error}</div>}
        <div className="col" style={{ gap: 8 }}>
          {[...(found ? [found] : []), ...(cat.data?.items.filter((x) => x.voiceId !== found?.voiceId) ?? [])].map((v) => (
            <div key={v.voiceId} className="list-item" style={{ alignItems: 'flex-start' }}>
              <button className="btn icon" onClick={async () => {
                if (p.on === v.voiceId) return p.stop();
                try { p.play(v.voiceId, (await api<{ url: string }>(`/api/voices/preview/${v.voiceId}`)).url); } catch { p.play(v.voiceId, v.preview); }
              }}>{p.on === v.voiceId ? <Square size={13} /> : <Play size={14} />}</button>
              <div className="grow" style={{ minWidth: 0 }}>
                <div className="row" style={{ gap: 8 }}><span className="sm b ell">{v.name}</span>
                  {v.top && <Tag tone="violet"><Star size={11} />лучший</Tag>}
                  {!v.native && <Tag tone="amber">с акцентом</Tag>}</div>
                <div className="xs muted">{[SEX[v.gender], AGE[v.age], v.usageYear ? `озвучил ${big(v.usageYear)} символов за год` : '', v.added ? `добавили ${big(v.added)} раз` : ''].filter(Boolean).join(' · ')}</div>
                {v.description && <div className="xs muted" style={{ marginTop: 3 }}>{v.description}</div>}
              </div>
              {mine.has(v.voiceId) ? <Tag tone="green"><Check size={12} />есть</Tag>
                : <button className="btn" disabled={adding !== null} onClick={() => add(v)}>{adding === v.voiceId ? <Loader2 size={14} className="spin" /> : <Plus size={14} />}Добавить</button>}
            </div>
          ))}
          {cat.data && !cat.data.items.length && !found && <div className="sm muted">Ничего не найдено</div>}
        </div>
      </div>
    </Modal>
  );
}

/** Фильтры страницы голосов — в верхнем ряду «Ресурсов» справа */
export interface VoiceFilter { lang: string; sex: string; fav: boolean }
export function VoiceFilters({ f, set }: { f: VoiceFilter; set: (f: VoiceFilter) => void }) {
  const langs = useLangs();
  return (
    <div className="row" style={{ gap: 8 }}>
      <button className={`btn ${f.fav ? 'primary' : ''}`} onClick={() => set({ ...f, fav: !f.fav })}><Star size={15} fill={f.fav ? 'currentColor' : 'none'} />Избранные</button>
      <Select style={{ width: 150 }} value={f.lang} onChange={(v) => set({ ...f, lang: v })} options={[{ id: 'all', label: 'Все языки' }, ...langs]} />
      <Select style={{ width: 140 }} value={f.sex} onChange={(v) => set({ ...f, sex: v })} options={[{ id: '', label: 'Любой пол' }, { id: 'male', label: 'Мужские' }, { id: 'female', label: 'Женские' }]} />
    </div>
  );
}

export default function Voices({ f }: { f: VoiceFilter }) {
  const { resVersion } = useApp();
  const langs = useLangs();
  const st = useApi<Settings>('/api/settings');
  const mine = useApi<{ defaults: Record<string, string>; favorites: string[]; items: (Mine & { language: string; favorite?: boolean })[] }>('/api/voices?language=all', [resVersion]);
  useEffect(() => {  // голоса могли добавить в Lumean со стороны — при возврате в окно список свежий
    const f = () => mine.reload();
    window.addEventListener('focus', f);
    return () => window.removeEventListener('focus', f);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const p = usePlayer();
  const setDefault = async (id: string, language: string) => {
    // основной голос — свой у каждого языка; у языка канала он же голос по умолчанию
    const vd = { ...st.data?.voice_defaults, [language]: id };
    const json = language === st.data?.channel_language ? { voice_defaults: vd, voice_template: id } : { voice_defaults: vd };
    try { await api<Settings>('/api/settings', { method: 'PUT', json }); st.reload(); mine.reload(); toast('Основной голос выбран'); }
    catch (e) { toast((e as Error).message); }
  };
  // избранное — сразу на экране, без перечитывания всего списка голосов
  const [favs, setFavs] = useState<string[] | null>(null);
  const fav = favs ?? mine.data?.favorites ?? [];
  const toggleFav = async (id: string) => {
    const next = fav.includes(id) ? fav.filter((x) => x !== id) : [...fav, id];
    setFavs(next);
    try { await api<Settings>('/api/settings', { method: 'PUT', json: { voice_favorites: next } }); }
    catch (e) { setFavs(fav); toast((e as Error).message); }
  };
  const items = (mine.data?.items ?? []).map((v) => ({ ...v, favorite: fav.includes(v.id) }))
    .filter((v) => (f.lang === 'all' || v.language === f.lang) && (!f.sex || v.gender === f.sex) && (!f.fav || v.favorite))
    .sort((a, b) => Number(b.favorite) - Number(a.favorite));
  const langName = (c: string) => langs.find((l) => l.id === c)?.label ?? c.toUpperCase();

  return (
    <div className="layout" style={{ gridTemplateColumns: 'minmax(0,1fr)', height: '100%' }}>
      <div className="col" style={{ gap: 12, minWidth: 0 }}>
        {mine.data && !items.length && <div className="col muted sm" style={{ alignItems: 'center', gap: 10, padding: '60px 0' }}><Mic size={22} />{f.fav ? 'Избранных голосов нет' : 'Голосов нет'}</div>}
        {mine.error && <div className="sm" style={{ color: 'var(--red)' }}>{mine.error}</div>}
        {!mine.data && !mine.error && <div className="row sm muted" style={{ gap: 8 }}><Loader2 size={15} className="spin" />Загружаю голоса Lumean</div>}
        <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))' }}>
          {items.map((v) => {
            const url = v.preview;
            const main = mine.data!.defaults[v.language] === v.id;
            return (
              <div key={v.id} className={`card ${main ? 'on' : ''}`} style={{ gap: 12 }}>
                <div className="row" style={{ gap: 12, alignItems: 'flex-start' }}>
                  <button className="btn icon" style={{ borderRadius: '50%', flexShrink: 0 }} disabled={!url}
                    onClick={() => url && p.toggle(v.id, url)}>{p.on === v.id ? <Square size={13} /> : <Play size={14} />}</button>
                  <div className="grow" style={{ minWidth: 0 }}>
                    <div className="b ell">{v.name.split(' - ')[0]}</div>
                    {v.name.includes(' - ') && <div className="xs muted ell">{v.name.split(' - ').slice(1).join(' - ')}</div>}
                    <div className="xs muted ell" style={{ marginTop: 2 }}>{[langName(v.language), SEX[v.gender], AGE[v.age]].filter(Boolean).join(' · ')}</div>
                  </div>
                  <button className="btn ghost icon" title={v.favorite ? 'Убрать из избранного' : 'В избранное'} onClick={() => toggleFav(v.id)}
                    style={{ color: v.favorite ? '#ffd84a' : undefined, flexShrink: 0 }}><Star size={17} fill={v.favorite ? '#ffd84a' : 'none'} /></button>
                </div>
                <div className="row" style={{ justifyContent: 'space-between' }}>
                  <span className="xs muted mono">{v.model}</span>
                  {main ? <Tag tone="violet"><Check size={11} />основной · {langName(v.language)}</Tag> : <button className="btn small" onClick={() => setDefault(v.id, v.language)}>Сделать основным</button>}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
