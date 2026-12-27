import { useState } from 'react';
import { CheckCircle2, Circle, Loader2, Sparkles, RefreshCw } from 'lucide-react';
import { api } from '../api/client';
import { useApi } from '../api/hooks';
import type { Settings } from '../api/types';
import { Modal, Select, toast } from '../components/ui';
import KeysModal from './KeysModal';
import { VoiceModal, useLangs } from './Voices';
import HostModal from './HostModal';

interface Setup { claude: boolean; flow: boolean; lumean: boolean; voice: boolean; host: boolean; ready: boolean; language: string; channel: string }

function Step({ n, done, title, text, optional, children }: { n: number; done: boolean; title: string; text: string; optional?: boolean; children?: React.ReactNode }) {
  return (
    <div className="row" style={{ alignItems: 'flex-start', gap: 14, padding: '12px 0', borderBottom: '1px solid var(--line)' }}>
      <span style={{ marginTop: 2 }}>{done ? <CheckCircle2 size={20} color="var(--green)" /> : <Circle size={20} className="muted" />}</span>
      <div className="grow" style={{ minWidth: 0 }}>
        <div className="b">{n}. {title}{optional && <span className="xs muted"> · необязательно</span>}</div>
        <div className="xs muted" style={{ marginTop: 2 }}>{text}</div>
      </div>
      <div className="row" style={{ gap: 8, flexShrink: 0 }}>{children}</div>
    </div>
  );
}

/** Мастер первого запуска: всё, без чего программа не работает на новом компьютере. */
export default function SetupModal({ onClose }: { onClose: () => void }) {
  const langs = useLangs();
  const setup = useApi<Setup>('/api/setup');
  const st = useApi<Settings>('/api/settings');
  const [sub, setSub] = useState<'lumean' | 'voice' | 'host' | null>(null);
  const [busy, setBusy] = useState(false);
  const voices = useApi<{ default: string; items: { id: string; name: string }[] }>(setup.data?.lumean ? '/api/voices' : null, [setup.data?.lumean, sub]);
  const s = setup.data;

  const put = async (patch: Partial<Settings>) => {
    try { st.setData(await api<Settings>('/api/settings', { method: 'PUT', json: patch })); setup.reload(); } catch (e) { toast((e as Error).message); }
  };
  const flowSignin = async () => {
    setBusy(true);
    try {
      const acc = await api<{ accounts: { n: number }[] }>('/api/flow/accounts');
      if (acc.accounts.length) await api(`/api/flow/accounts/${acc.accounts[0].n}/signin`, { method: 'POST' });
      else await api('/api/flow/accounts', { method: 'POST' });
      toast('Открылось окно Chrome с Google Flow — войдите в аккаунт, потом нажмите «Проверить»');
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const flowCheck = async () => {
    setBusy(true);
    try {
      const acc = await api<{ accounts: { n: number }[] }>('/api/flow/accounts');
      for (const a of acc.accounts) await api(`/api/flow/accounts/${a.n}/check`, { method: 'POST' });
      setup.reload();
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const later = async () => { await put({ setup_dismissed: true }); onClose(); };

  return (
    <>
      <Modal icon={<Sparkles size={18} color="#fff" />} title="Готовность к работе" width={720} style={{ maxHeight: '92vh', display: 'flex', flexDirection: 'column' }} onClose={onClose} footer={<>
        <span className="xs muted grow">{s && (s.ready ? 'Всё обязательное готово' : 'Обязательно: Claude Code, Google Flow, Lumean, голос')}</span>
        {!s?.ready && <button className="btn" onClick={later}>Позже</button>}
        <button className="btn primary" disabled={!s?.ready} onClick={onClose}>Готово</button>
      </>}>
          <div style={{ padding: '6px 24px 12px', overflow: 'auto' }}>
            {!s || !st.data ? <div className="row sm muted" style={{ gap: 8, padding: 20 }}><Loader2 size={15} className="spin" />Проверяю</div> : <>
              <Step n={1} done={s.claude} title="Claude Code" text={s.claude ? 'Установлен — пишет сценарии, проверки и план сцен' : 'Установите Claude Code и войдите в свой аккаунт Claude, затем нажмите «Проверить»'}>
                {!s.claude && <button className="btn" onClick={() => setup.reload()}><RefreshCw size={14} />Проверить</button>}
              </Step>
              <Step n={2} done title="Язык канала" text="На нём пишутся сценарии и подбираются голоса">
                <Select style={{ width: 140 }} value={st.data.channel_language} onChange={(v) => put({ channel_language: v as Settings['channel_language'] })} options={langs} />
              </Step>
              <Step n={3} done={s.flow} title="Google Flow" text={s.flow ? 'Вход выполнен — картинки сцен, ведущий, видео' : 'Войдите в аккаунт Google в окне Flow (отдельное окно Chrome программы)'}>
                {!s.flow && <button className="btn" disabled={busy} onClick={flowSignin}>Войти</button>}
                <button className="btn ghost" disabled={busy} onClick={flowCheck}>{busy ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />}Проверить</button>
              </Step>
              <Step n={4} done={s.lumean} title="Lumean" text={s.lumean ? 'Ключ сохранён — озвучка голосами ElevenLabs' : 'API-ключ из кабинета Lumean — озвучка и точные тайм-коды субтитров'}>
                <button className="btn" onClick={() => setSub('lumean')}>{s.lumean ? 'Заменить ключ' : 'Ввести ключ'}</button>
              </Step>
              <Step n={5} done={s.voice} title="Голос диктора" text={s.voice ? 'Выбран — им читаются все ролики' : 'Без голоса нельзя создать проект'}>
                {!!voices.data?.items.length && <Select style={{ width: 210 }} value={voices.data.default} onChange={async (v) => { await put({ voice_template: v }); voices.reload(); }}
                  options={[...(voices.data.default ? [] : [{ id: '', label: 'Выберите голос' }]), ...voices.data.items.map((v) => ({ id: v.id, label: v.name.split(' - ')[0] }))]} />}
                <button className="btn" disabled={!s.lumean} onClick={() => setSub('voice')}>{voices.data?.items.length ? 'Добавить' : 'Выбрать голос'}</button>
              </Step>
              <Step n={6} done={s.host} optional title="Ведущий" text="Человек в кружке, который «читает» историю — вступление и петля">
                <button className="btn" disabled={!s.flow} onClick={() => setSub('host')}>{s.host ? 'Ещё ведущий' : 'Создать'}</button>
              </Step>
            </>}
          </div>
      </Modal>
      {sub === 'lumean' && <KeysModal service="lumean" onClose={() => { setSub(null); setup.reload(); }} />}
      {sub === 'voice' && <VoiceModal onClose={() => { setSub(null); setup.reload(); }} onAdded={() => setup.reload()} />}
      {sub === 'host' && <HostModal onClose={() => { setSub(null); setup.reload(); }} onAdded={() => setup.reload()} />}
    </>
  );
}
