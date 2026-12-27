import { useState } from 'react';
import { Sparkles, RefreshCw, Trash2, Copy } from 'lucide-react';
import { api, fileUrl } from '../api/client';
import { useApi } from '../api/hooks';
import type { Style } from '../api/types';
import { ask, toast } from '../components/ui';
import DetailWindow from '../components/DetailWindow';
import { Zoomable } from '../components/Zoom';

/** Окно стиля. Без style — новый стиль; со style — просмотр (встроенный) или правка (свой).
 *  Описание стиля уходит во Flow к каждой картинке, поэтому пишется по-английски, как у встроенных. */
export default function StyleModal({ style: given, onClose, onAdded }: { style?: Style; onClose: () => void; onAdded: () => void }) {
  const [copyOf, setCopyOf] = useState<Style | null>(null);  // «создать на основе встроенного»
  const style = copyOf ? undefined : given;
  const all = useApi<Style[]>('/api/resources/styles');
  const own = !style || style.custom;
  const [name, setName] = useState(given?.name ?? '');
  const [desc, setDesc] = useState(given?.prompt ?? '');
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    try {
      if (style?.custom) await api(`/api/styles/${style.id}`, { method: 'PATCH', json: { name, desc } });
      else await api('/api/styles', { method: 'POST', json: { name, desc } });
      toast(style?.custom ? 'Стиль сохранён' : 'Стиль добавлен, Flow рисует образец'); onAdded(); onClose();
    } catch (e) { toast((e as Error).message); setBusy(false); }
  };
  const act = async (path: string, method: string, ok: string) => {
    try { await api(path, { method }); toast(ok); onAdded(); onClose(); } catch (e) { toast((e as Error).message); }
  };

  return (
    <DetailWindow onClose={onClose}
      title={<h2 style={{ margin: 0 }}>{!style ? 'Новый стиль' : style.custom ? style.name : `${style.name} · встроенный`}</h2>}
      media={<div className="col" style={{ gap: 14 }}>
        {style?.image ? <Zoomable src={fileUrl(style.image)!}><img src={fileUrl(style.image)} alt="" style={{ width: '100%', maxHeight: 380, aspectRatio: '16/9', objectFit: 'cover', borderRadius: 14, display: 'block' }} /></Zoomable>
          : <div className="shot muted sm" style={{ aspectRatio: '16/9', maxHeight: 380, display: 'grid', placeItems: 'center' }}>{style ? 'образец рисуется' : 'образец нарисуется после сохранения'}</div>}
        <span className="label" style={{ margin: 0 }}>Встроенные стили — как они описаны</span>
        <div className="col" style={{ gap: 6 }}>
          {all.data?.filter((x) => !x.custom).map((x) => (
            <div key={x.id} className="row xs" style={{ gap: 10, alignItems: 'flex-start' }}>
              <b style={{ width: 190, flexShrink: 0 }}>{x.name}</b><span className="muted grow mono">{x.prompt}</span>
              {own && <button className="btn ghost icon" title="Взять за основу" onClick={() => setDesc(x.prompt)}><Copy size={13} /></button>}
            </div>))}
        </div>
      </div>}
      side={<>
        <div className="field"><span>Название</span><input className="input" value={name} maxLength={40} disabled={!own} onChange={(e) => setName(e.target.value)} placeholder="Акварель" /></div>
        <div className="field"><span>Как выглядят картинки (для Flow, по-английски)</span>
          <textarea className="textarea mono" rows={7} maxLength={400} value={desc} disabled={!own} onChange={(e) => setDesc(e.target.value)}
            placeholder="soft watercolor painting, warm washed colors, visible paper texture, gentle evening light" /></div>
      </>}
      footer={<>
        {style && <button className="btn ghost" onClick={() => act(`/api/styles/${style.id}/redraw`, 'POST', 'Flow рисует образец заново')}><RefreshCw size={15} />Нарисовать образец заново</button>}
        {style?.custom && <button className="btn ghost" onClick={async () => { if (await ask(`Удалить стиль «${style.name}»?`, { ok: 'Удалить', danger: true })) act(`/api/styles/${style.id}`, 'DELETE', 'Стиль удалён'); }}><Trash2 size={15} />Удалить</button>}
        <span className="grow" />
        <button className="btn" onClick={onClose}>Закрыть</button>
        {own ? <button className="btn primary" disabled={busy || !name.trim() || desc.trim().length < 5} onClick={save}><Sparkles size={15} />{style ? 'Сохранить' : 'Добавить'}</button>
          : <button className="btn primary" onClick={() => { setCopyOf(given!); setName(`${given!.name} — мой`); }}><Copy size={15} />Создать на его основе</button>}
      </>}
    />
  );
}
