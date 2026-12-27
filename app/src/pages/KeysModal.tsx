import { useEffect, useState } from 'react';
import { KeyRound } from 'lucide-react';
import { api } from '../api/client';
import { Modal, toast } from '../components/ui';

export type KeyService = 'reddit' | 'lumean' | 'cheap_ai';

const fields: Record<KeyService, { title: string; items: [string, string, 'text' | 'password'][] }> = {
  reddit: {
    title: 'Ключи Reddit',
    items: [
      ['reddit_client_id', 'Идентификатор приложения', 'text'],
      ['reddit_client_secret', 'Секрет приложения', 'password'],
      ['reddit_username', 'Имя пользователя Reddit', 'text'],
      ['reddit_password', 'Пароль Reddit', 'password'],
    ],
  },
  lumean: { title: 'Ключ Lumean', items: [['lumean_api_key', 'API-ключ', 'password']] },
  cheap_ai: { title: 'Ключ дополнительного ИИ', items: [['cheap_ai_key', 'API-ключ', 'password']] },
};

export default function KeysModal({ service, onClose }: { service: KeyService; onClose: () => void }) {
  const f = fields[service];
  const [has, setHas] = useState<Record<string, boolean>>({});
  const [vals, setVals] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => { api<Record<string, boolean>>('/api/secrets').then(setHas).catch(() => {}); }, []);

  const save = async () => {
    setBusy(true);
    try {
      for (const [name] of f.items) if (vals[name]?.trim()) await api(`/api/secrets/${name}`, { method: 'PUT', json: { value: vals[name] } });
      toast('Сохранено в защищённом хранилище Windows');
      onClose();
    } catch (e) { toast(String((e as Error).message)); } finally { setBusy(false); }
  };

  return (
    <Modal icon={<KeyRound size={18} color="#fff" />} title={f.title} width={520} onClose={onClose} footer={<>
      <span className="grow" />
      <button className="btn" onClick={onClose}>Отмена</button>
      <button className="btn primary" disabled={busy || !Object.values(vals).some((v) => v.trim())} onClick={save}>Сохранить</button>
    </>}>
        <div style={{ padding: '18px 24px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          {f.items.map(([name, label, type]) => (
            <label key={name} className="field">
              <span>{label}</span>
              <input className="input" type={type} autoComplete="off" spellCheck={false} value={vals[name] ?? ''}
                placeholder={has[name] ? '•••••••• сохранено' : ''} onChange={(e) => setVals({ ...vals, [name]: e.target.value })} />
            </label>
          ))}
        </div>
    </Modal>
  );
}
