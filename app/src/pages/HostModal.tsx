import { useState } from 'react';
import { UserRound, Sparkles, Dices } from 'lucide-react';
import { randomLook, randomOutfit, randomSetting, type Gender } from './hostIdeas';
import { api } from '../api/client';
import { Modal, Seg, Toggle, toast } from '../components/ui';
import { HOST_GEN, HostGenFields } from './hostGen';

/** Окно «Добавить ведущего»: форма → Flow рисует портрет (бесплатно), «Подходит» или «Другой вариант» — на вкладке «Ведущие». */
export default function HostModal({ onClose, onAdded }: { onClose: () => void; onAdded: () => void }) {
  // при каждом открытии — новое случайное сочетание внешности, одежды и обстановки
  const [f, setF] = useState(() => ({
    name: 'Ведущий', gender: 'male' as Gender, age: 'middle',
    look: randomLook('male'), outfit: randomOutfit('male'), setting: randomSetting(), mic: true, papers: true, gen: HOST_GEN,
  }));
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<typeof f>) => setF({ ...f, ...patch });

  const create = async () => {
    setBusy(true);
    try {
      await api('/api/hosts', { method: 'POST', json: f });
      toast('Flow рисует портрет ведущего — он появится на вкладке «Ведущие»');
      onAdded(); onClose();
    } catch (e) { toast((e as Error).message); setBusy(false); }
  };

  return (
    <Modal icon={<UserRound size={18} color="#fff" />} title="Добавить ведущего" width={620} onClose={onClose} footer={<>
      <span className="grow" />
      <button className="btn" onClick={onClose}>Отмена</button>
      <button className="btn primary" disabled={busy || !f.name.trim()} onClick={create}><Sparkles size={15} />Нарисовать портрет</button>
    </>}>
        <div style={{ padding: '18px 24px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          <label className="field"><span>Имя (для себя)</span><input className="input" value={f.name} maxLength={40} onChange={(e) => set({ name: e.target.value })} /></label>
          <div className="row" style={{ gap: 16 }}>
            <div className="field"><span>Пол</span><Seg<Gender> value={f.gender} onChange={(v) => set({ gender: v, look: randomLook(v), outfit: randomOutfit(v), name: v === 'female' ? (f.name === 'Ведущий' ? 'Ведущая' : f.name) : (f.name === 'Ведущая' ? 'Ведущий' : f.name) })} options={[{ id: 'male', label: 'Мужчина' }, { id: 'female', label: 'Женщина' }]} /></div>
            <div className="field"><span>Возраст</span><Seg value={f.age} onChange={(v) => set({ age: v })} options={[{ id: 'young', label: '~28' }, { id: 'adult', label: '~40' }, { id: 'middle', label: '~50' }, { id: 'senior', label: '~65' }]} /></div>
          </div>
          <Idea label="Внешность" rows={2} max={600} value={f.look} onChange={(v) => set({ look: v })} onDice={() => set({ look: randomLook(f.gender) })} />
          <Idea label="Одежда" rows={1} max={300} value={f.outfit} onChange={(v) => set({ outfit: v })} onDice={() => set({ outfit: randomOutfit(f.gender) })} />
          <Idea label="Обстановка за спиной" rows={2} max={300} value={f.setting} onChange={(v) => set({ setting: v })} onDice={() => set({ setting: randomSetting() })} />
          <div className="row sm"><span className="grow">Микрофон с поп-фильтром закрывает рот (голос Lumean без синхронизации губ)</span><Toggle on={f.mic} onChange={(v) => set({ mic: v })} /></div>
          <div className="row sm"><span className="grow">Листы с текстом в руках</span><Toggle on={f.papers} onChange={(v) => set({ papers: v })} /></div>
          <div className="sep" style={{ margin: '4px 0' }} />
          <span className="label" style={{ margin: 0 }}>Генерация</span>
          <HostGenFields g={f.gen} onChange={(gen) => set({ gen })} />
        </div>
    </Modal>
  );
}

/** Поле с кубиком: кубик подставляет новый случайный вариант, текст можно и поправить руками. */
function Idea({ label, rows, max, value, onChange, onDice }: { label: string; rows: number; max: number; value: string; onChange: (v: string) => void; onDice: () => void }) {
  return (
    <div className="field">
      <span className="row" style={{ justifyContent: 'space-between' }}>{label}
        <button type="button" className="btn ghost small" title="Другой вариант" onClick={onDice}><Dices size={14} />Другой</button></span>
      <textarea className="textarea" rows={rows} maxLength={max} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}
