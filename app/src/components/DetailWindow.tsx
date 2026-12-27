import type { ReactNode } from 'react';
import { X } from 'lucide-react';
import { useEscape } from './ui';

/** Широкое окно подробностей поверх страницы (ведущий, герой, сцена): слева — картинки и видео крупно,
 *  справа — поля и действия. Закрывается по Esc и щелчку мимо окна. Вместо узких панелей справа. */
export default function DetailWindow({ title, onClose, media, side, footer }: {
  title: ReactNode; onClose: () => void; media: ReactNode; side: ReactNode; footer?: ReactNode;
}) {
  useEscape((e) => { if (!(e.target as HTMLElement)?.closest?.('input,textarea')) onClose(); });
  return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ width: 'min(1320px, 100%)', height: 'auto', maxHeight: '100%' }}>
        <div className="modal-h">
          <div className="grow" style={{ minWidth: 0 }}>{title}</div>
          <button className="btn ghost icon" onClick={onClose}><X size={18} /></button>
        </div>
        <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 420px' }}>
          <div style={{ overflow: 'auto', padding: 24 }}>{media}</div>
          <div style={{ overflow: 'auto', padding: 20, borderLeft: '1px solid var(--line)', display: 'flex', flexDirection: 'column', gap: 14 }}>{side}</div>
        </div>
        {footer && <div className="modal-f">{footer}</div>}
      </div>
    </div>
  );
}
