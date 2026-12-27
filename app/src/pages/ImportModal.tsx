import { useState } from 'react';
import { Plus } from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context';
import type { Story } from '../data/story';
import { Modal, Seg, Select, toast } from '../components/ui';

/** Своя история: ссылка на Reddit, свой текст (Claude пишет по нему сценарий) или готовый сценарий (озвучивается слово в слово).
 *  onAdded — куда отдать новую историю (мастер проекта сразу её выбирает); без него открывается карточка истории. */
export default function ImportModal({ onClose, onAdded, initial = 'text' }: { onClose: () => void; onAdded?: (id: string) => void; initial?: 'url' | 'text' | 'script' }) {
  const { directions, reloadStories, openStory } = useApp();
  const [mode, setMode] = useState<'url' | 'text' | 'script'>(initial);
  const [url, setUrl] = useState('');
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [dir, setDir] = useState('');
  const [busy, setBusy] = useState(false);
  const ok = mode === 'url' ? url.trim().length > 10 : text.trim().length > 50;

  const save = async () => {
    setBusy(true);
    try {
      const s = await api<Story>('/api/stories/import', { method: 'POST', json: mode === 'url' ? { url: url.trim(), directionId: dir || null } : { title, text, kind: mode === 'script' ? 'script' : 'story', directionId: dir || null } });
      await reloadStories();
      onClose();
      if (onAdded) onAdded(s.id); else openStory(s.id);
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <Modal icon={<Plus size={18} color="#fff" />} title="Своя история" width={960} onClose={onClose} footer={<>
      <span className="grow" />
      <button className="btn" onClick={onClose}>Отмена</button>
      <button className="btn primary" disabled={busy || !ok} onClick={save}>Добавить</button>
    </>}>
        <div style={{ padding: '18px 24px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="full-seg seg-even"><Seg value={mode} onChange={setMode} options={[{ id: 'text', label: 'Своя история' }, { id: 'script', label: 'Готовый сценарий' }, { id: 'url', label: 'Ссылка на Reddit' }]} /></div>
          {mode === 'url'
            ? <label className="field"><span>Ссылка на пост</span><input className="input" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.reddit.com/r/…/comments/…" /></label>
            : <>
              <label className="field"><span>Название</span><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} /></label>
              <label className="field"><span>{mode === 'script' ? 'Сценарий — озвучивается слово в слово, на языке ролика' : 'Текст истории — Claude напишет по ней сценарий'}</span><textarea className="textarea" rows={18} value={text} onChange={(e) => setText(e.target.value)} /></label>
            </>}
          <label className="field"><span>Направление</span>
            <Select style={{ width: '100%' }} value={dir} onChange={setDir} options={[{ id: '', label: 'Без направления' }, ...directions.map((d) => ({ id: d.id, label: d.name, dot: d.color }))]} />
          </label>
        </div>
    </Modal>
  );
}
