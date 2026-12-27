import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Maximize2, X } from 'lucide-react';
import { ClickVideo } from './ui';

type Item = { src: string; video?: boolean; loop?: boolean };
const Ctx = createContext<(i: Item) => void>(() => {});

/** Просмотр картинки или видео на весь экран — поверх всего, закрывается по Esc и щелчком мимо. */
export function ZoomProvider({ children }: { children: ReactNode }) {
  const [item, setItem] = useState<Item | null>(null);
  useEffect(() => {
    if (!item) return;
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopImmediatePropagation(); setItem(null); } };
    addEventListener('keydown', k, true);
    return () => removeEventListener('keydown', k, true);
  }, [item]);
  return (
    <Ctx.Provider value={setItem}>
      {children}
      {item && createPortal(
        <div className="zoom-bg" onMouseDown={(e) => e.target === e.currentTarget && setItem(null)}>
          {item.video
            ? <ClickVideo src={item.src} loop={item.loop} auto className="zoom-media" />
            : <img src={item.src} alt="" className="zoom-media" onClick={() => setItem(null)} />}
          <button className="btn icon zoom-x" onClick={() => setItem(null)}><X size={20} /></button>
        </div>, document.body)}
    </Ctx.Provider>
  );
}

const useZoom = () => useContext(Ctx);

/** Обёртка: картинка открывается щелчком, у видео — кнопка «на весь экран» в углу. */
export function Zoomable({ src, video, loop, children }: Item & { children: ReactNode }) {
  const open = useZoom();
  return (
    <div className="zoomable" style={{ position: 'relative', cursor: video ? undefined : 'zoom-in' }} onClick={video ? undefined : (e) => { e.stopPropagation(); open({ src }); }}>
      {children}
      <button className="btn icon zoom-btn" title="На весь экран" onClick={(e) => { e.stopPropagation(); open({ src, video, loop }); }}><Maximize2 size={15} /></button>
    </div>
  );
}
