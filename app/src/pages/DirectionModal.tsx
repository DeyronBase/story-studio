import { useState } from 'react';
import { Radar, Sparkles, Loader2 } from 'lucide-react';
import { api } from '../api/client';
import type { Direction } from '../api/types';
import { Modal, Toggle, ask, toast } from '../components/ui';

const split = (s: string) => s.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);

export default function DirectionModal({ dir, onClose, onSaved }: { dir: Direction | null; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(dir?.name ?? '');
  const [subs, setSubs] = useState(dir?.subreddits.join(', ') ?? '');
  const [words, setWords] = useState(dir?.keywords.join(', ') ?? '');
  const [minWords, setMinWords] = useState(dir?.minWords ?? 1200);
  const [minUp, setMinUp] = useState(dir?.minUpvotes ?? 1000);
  const [upd, setUpd] = useState(dir?.requireUpdates ?? false);
  const [busy, setBusy] = useState(false);
  const [topic, setTopic] = useState('');
  const [why, setWhy] = useState('');
  const [thinking, setThinking] = useState(false);
  // Claude подбирает сообщества и слова по теме, описанной по-русски, — не нужно знать Reddit
  const suggest = async () => {
    setThinking(true);
    try {
      const d = await api<{ name: string; subreddits: string[]; keywords: string[]; minWords: number; minUpvotes: number; why: string }>('/api/directions/suggest', { method: 'POST', json: { topic } });
      if (!name.trim()) setName(d.name);
      setSubs(d.subreddits.join(', ')); setWords(d.keywords.join(', ')); setMinWords(d.minWords); setMinUp(d.minUpvotes); setWhy(d.why);
      if (!d.subreddits.length) toast('Подходящих сообществ не нашлось — опишите тему иначе');
    } catch (e) { toast((e as Error).message); } finally { setThinking(false); }
  };

  const save = async () => {
    setBusy(true);
    const body = { name, subreddits: split(subs), keywords: split(words), minWords, minUpvotes: minUp, requireUpdates: upd };
    try {
      await api(dir ? `/api/directions/${dir.id}` : '/api/directions', { method: dir ? 'PATCH' : 'POST', json: body });
      onSaved(); onClose();
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const remove = async () => {
    if (!dir || !await ask(`Удалить направление «${dir.name}»?`, { ok: 'Удалить', danger: true })) return;
    try { await api(`/api/directions/${dir.id}`, { method: 'DELETE' }); onSaved(); onClose(); }
    catch (e) { toast((e as Error).message); }
  };

  return (
    <Modal icon={<Radar size={18} color="#fff" />} title={dir ? 'Направление' : 'Новое направление'} width={620} onClose={onClose} footer={<>
      {dir ? <button className="btn ghost" style={{ color: 'var(--red)' }} onClick={remove}>Удалить</button> : null}
      <span className="grow" />
      <button className="btn" onClick={onClose}>Отмена</button>
      <button className="btn primary" disabled={busy || !name.trim()} onClick={save}>Сохранить</button>
    </>}>
        <div style={{ padding: '18px 24px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="field"><span>Какие истории искать — своими словами</span>
            <div className="row" style={{ gap: 8 }}>
              <input className="input grow" value={topic} onChange={(e) => setTopic(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && topic.trim().length > 2 && suggest()}
                placeholder="Например: соседи-скандалисты и месть им" />
              <button className="btn primary" disabled={thinking || topic.trim().length < 3} onClick={suggest}>
                {thinking ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />}Подобрать</button>
            </div>
            {why && <span className="xs muted" style={{ marginTop: 4 }}>{why}</span>}
          </div>
          <div className="sep" />
          <label className="field"><span>Название</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="field"><span>Сообщества Reddit (через запятую)</span><textarea className="textarea" rows={2} value={subs} onChange={(e) => setSubs(e.target.value)} placeholder="AmItheAsshole, BestofRedditorUpdates" /></label>
          <label className="field"><span>Ключевые слова (через запятую)</span><textarea className="textarea" rows={2} value={words} onChange={(e) => setWords(e.target.value)} /></label>
          <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 14 }}>
            <label className="field"><span>Минимум слов</span><input className="input" type="number" min={0} value={minWords} onChange={(e) => setMinWords(+e.target.value)} /></label>
            <label className="field"><span>Минимум голосов</span><input className="input" type="number" min={0} value={minUp} onChange={(e) => setMinUp(+e.target.value)} /></label>
          </div>
          <div className="row sm"><span className="grow">Только с обновлениями автора</span><Toggle on={upd} onChange={setUpd} /></div>
        </div>
    </Modal>
  );
}
