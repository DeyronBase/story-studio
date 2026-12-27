import { useEffect, useState } from 'react';
import { useApi } from '../api/hooks';
import { api } from '../api/client';
import { toast } from './ui';

interface Lim { id: string; name: string; value: string; sub: string; pct: number | null }
const colors: Record<string, string> = { claude: '#f0a27a', flow: 'var(--amber)', lumean: 'var(--cyan)' };

/** Нижняя панель лимитов: реальные данные с сервера, обновление раз в минуту. */
export default function Limits() {
  const { data, reload } = useApi<Lim[]>('/api/limits');
  useEffect(() => { const t = setInterval(reload, 60_000); return () => clearInterval(t); }, [reload]);
  const [busy, setBusy] = useState(false);
  const refreshClaude = async () => {
    setBusy(true);
    try { await api('/api/limits/claude', { method: 'POST' }); reload(); } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const items = data ?? ['Лимит Claude', 'Кредиты Flow', 'Lumean'].map((n, i) => ({ id: ['claude', 'flow', 'lumean'][i], name: n, value: '…', sub: '', pct: null }));
  return (
    <div className="sys">
      {items.map((r) => {
        const c = colors[r.id] ?? 'var(--muted)';
        return (
          <div key={r.id} className="sys-item" title={r.id === 'claude' ? 'Обновить лимиты Claude' : undefined}
            style={r.id === 'claude' ? { cursor: 'pointer', opacity: busy ? 0.6 : 1 } : undefined} onClick={r.id === 'claude' && !busy ? refreshClaude : undefined}>
            <div className="sys-row"><span className="dot" style={{ background: c, boxShadow: `0 0 8px ${c}` }} />{r.name}<b>{r.value}</b></div>
            <div className="sys-bar"><div style={{ width: `${r.pct ?? 0}%`, background: c }} /></div>
            <div className="xs muted">{r.sub || ' '}</div>
          </div>
        );
      })}
    </div>
  );
}
