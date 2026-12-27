import { AlertTriangle, Check, Clock, Loader2 } from 'lucide-react';
import { useApp, type StepId } from '../context';
import { fmt } from '../components/ui';
import ScriptStep from './steps/ScriptStep';
import CastStep from './steps/CastStep';
import ScenesStep from './steps/ScenesStep';
import VoiceStep from './steps/VoiceStep';
import VideoStep from './steps/VideoStep';

// порядок — как идёт работа: после сценария озвучка и персонажи со сценами идут одновременно
const steps: { id: StepId; t: string }[] = [
  { id: 'script', t: 'Сценарий' }, { id: 'voice', t: 'Озвучка' }, { id: 'cast', t: 'Персонажи' }, { id: 'scenes', t: 'Сцены' }, { id: 'video', t: 'Видео' },
];
const OLD_ORDER: StepId[] = ['script', 'cast', 'scenes', 'voice', 'video']; // так считало старое поле «шаг»

export default function ProjectView({ id }: { id: string }) {
  const { step, setStep, projects } = useApp();
  const p = projects.find((x) => x.id === id);
  if (!p) return null;
  const sub = (i: number) => i === 0 ? (p.scriptWords ? `${fmt(p.scriptWords)} слов` : p.status === 'failed' ? 'Ошибка' : 'Пишется…')
    : p.step >= 1 ? 'Открыть' : 'После сценария';
  return (
    <div className="full layout" style={{ gridTemplateRows: 'auto minmax(0,1fr)' }}>
      <div className="stepper">
        {steps.map((s, i) => {
          const g = p.stages?.find((x) => x.id === s.id);
          // без этапов от сервера — по старому полю «шаг»
          const oi = OLD_ORDER.indexOf(s.id);
          const st = g ? g.state : oi < p.step ? 'done' : oi === p.step && p.status === 'review' ? 'attn' : 'todo';
          const text = g ? g.text : st === 'attn' ? (p.note || 'Ждёт проверки') : st === 'done' ? 'Готово' : sub(oi);
          const cls = st === 'done' ? 'done' : st === 'run' ? 'run' : st === 'error' ? 'err' : st === 'queue' ? 'queue' : st === 'attn' ? 'attn' : '';
          return (
            <button key={s.id} className={`step ${cls} ${step === s.id ? 'on' : ''}`} onClick={() => setStep(s.id)}>
              <span className="n">{st === 'done' ? <Check size={13} /> : st === 'run' ? <Loader2 size={13} className="spin" />
                : st === 'error' ? <AlertTriangle size={12} /> : st === 'queue' ? <Clock size={12} /> : i + 1}</span>
              <span className="col" style={{ gap: 1, minWidth: 0 }}><span className="t">{s.t}</span><span className="s ell" title={text}>{text}</span></span>
            </button>
          );
        })}
      </div>
      {step === 'script' && <ScriptStep key={p.id} pid={p.id} />}
      {step === 'cast' && <CastStep key={p.id} pid={p.id} />}
      {step === 'scenes' && <ScenesStep key={p.id} pid={p.id} />}
      {step === 'voice' && <VoiceStep key={p.id} pid={p.id} />}
      {step === 'video' && <VideoStep key={p.id} pid={p.id} />}
    </div>
  );
}
