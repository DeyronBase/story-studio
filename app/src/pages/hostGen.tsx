import { Select, Seg } from '../components/ui';

/** Генерация ведущего — у каждого ведущего своя, отдельно от общей вкладки Flow (ведущему нужно качество). */
export interface HostGen { image: string; video: string; res: string }
export const HOST_GEN: HostGen = { image: 'nano_banana_3', video: 'omni_flash', res: '1080p' };

/** Модели картинок Flow — общий список для ведущего и для вкладки Flow */
export const IMAGE_MODELS = [{ id: 'nano_banana_3', label: 'Nano Banana 3' }, { id: 'nano_banana_21', label: 'Nano Banana 2.1' }, { id: 'nano_banana_2_lite', label: 'Nano Banana 2 Lite' }];
// во Flow сейчас (11.12.2026) из Veo 3.1 есть только Lite
const VID = [{ id: 'omni_flash', label: 'Omni Flash' }, { id: 'veo_31_lite', label: 'Veo 3.1 Lite' }];
const VNAME: Record<string, string> = Object.fromEntries(VID.map((v) => [v.id, v.label]));

/** Примерная цена ролика 8 с (Omni 1.2 Flash: 3 кредита за секунду в 720p, 1 — в 360p; 1080p — бесплатное увеличение 720p; проверено 28.12.2026). */
export function hostClipCost(g: HostGen): string {
  const c = g.video === 'omni_flash' ? (g.res === '360p' ? 8 : 24) : ({ veo_31_lite: 10, veo_31_fast: 20, veo_31_quality: 100 } as Record<string, number>)[g.video];
  return `${VNAME[g.video]}, ${g.res}, 8 с · ≈${c} кредитов за ролик`;
}

export function HostGenFields({ g, onChange }: { g: HostGen; onChange: (g: HostGen) => void }) {
  const omni = g.video === 'omni_flash';
  const res = !omni && g.res === '360p' ? '720p' : g.res;
  return (
    <div className="col" style={{ gap: 8 }}>
      <div className="row sm" style={{ gap: 10 }}><span className="grow">Картинки</span><Select style={{ width: 200 }} value={g.image === 'nano_banana_pro' ? 'nano_banana_3' : g.image} onChange={(v) => onChange({ ...g, image: v })} options={IMAGE_MODELS} /></div>
      <div className="row sm" style={{ gap: 10 }}><span className="grow">Видео</span><Select style={{ width: 200 }} value={g.video} onChange={(v) => onChange({ ...g, video: v, res: v !== 'omni_flash' && g.res === '360p' ? '720p' : g.res })} options={VID} /></div>
      <div className="row sm" style={{ gap: 10 }}><span className="grow">Качество</span><div className="full-seg" style={{ width: 200 }}><Seg value={res} onChange={(v) => onChange({ ...g, res: v })}
        options={['360p', '720p', '1080p'].map((x) => ({ id: x, label: x, disabled: !omni && x === '360p' }))} /></div></div>
    </div>
  );
}
