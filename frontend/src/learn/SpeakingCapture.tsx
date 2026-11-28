import { useEffect, useState, type ReactNode } from 'react';
import type { CuePoint } from '../api/speaking';
import { preparationRemaining } from './speakingPractice';
import type { SpeakingTake } from './speakingTutorModel';
import { useSpeakingRecorder } from './useSpeakingRecorder';

export function SpeakingQuestion({ text, cues }: { text: string; cues?: CuePoint[] }) {
  return <>
    <p lang="en" className="speaking-question-text">{text}</p>
    {!!cues?.length && <div className="speaking-cue-card">
      <p>主题卡提示要点</p>
      <ul lang="en">{cues.map(cue => <li key={cue.text}>{cue.text}</li>)}</ul>
    </div>}
  </>;
}

const timerText = (seconds: number) => Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');

export function SpeakingPreparation({ endsAt, seconds, disabled, onPrepare, children }: {
  endsAt?: number; seconds: number; disabled: boolean; onPrepare: () => void;
  children: (ready: boolean) => ReactNode;
}) {
  const [now, setNow] = useState(() => Date.now());
  const remaining = endsAt === undefined ? seconds : preparationRemaining(endsAt, now);
  useEffect(() => {
    if (endsAt === undefined) return;
    setNow(Date.now());
    const tick = window.setInterval(() => {
      const time = Date.now();
      setNow(time);
      if (time >= endsAt) window.clearInterval(tick);
    }, 200);
    return () => window.clearInterval(tick);
  }, [endsAt]);

  return <div className="speaking-preparation">
    {endsAt === undefined ? <button type="button" className="focus-button-secondary" disabled={disabled}
      onClick={onPrepare}>开始 {seconds} 秒准备</button>
      : remaining > 0 ? <p role="timer" aria-label="准备剩余时间">准备剩余 {timerText(remaining)}</p>
        : <p role="status">准备结束，可以开始录音。</p>}
    {children(endsAt !== undefined && remaining === 0)}
  </div>;
}

export function CaptureTake({ label, disabled, maxSeconds, onCapture, onBusyChange }: {
  label: string; disabled: boolean; maxSeconds?: number; onCapture: (take: SpeakingTake) => Promise<void>;
  onBusyChange?: (busy: boolean) => void;
}) {
  const recording = useSpeakingRecorder();
  const working = recording.status !== 'idle' || recording.pending;
  useEffect(() => {
    onBusyChange?.(working);
    return () => onBusyChange?.(false);
  }, [working, onBusyChange]);
  return <div className="speaking-capture">
    {recording.error && <p role="alert" className="focus-notice danger">{recording.error}</p>}
    {maxSeconds && <p>回答上限 {timerText(maxSeconds)}</p>}
    <p aria-live="polite">{recording.status === 'starting' ? '等待麦克风权限…'
      : recording.status === 'recording' ? '正在录音 · ' + recording.seconds + ' 秒'
        : recording.status === 'saving' ? '正在保存录音…' : '麦克风未录音'}</p>
    <div className="focus-actions">
      <button type="button" className="focus-button" disabled={disabled || working}
        onClick={() => void recording.start(onCapture, maxSeconds)}>{label}</button>
      <button type="button" className="focus-button-secondary" disabled={recording.status !== 'recording'}
        onClick={recording.stop}>停止录音</button>
      {recording.pending && <button type="button" className="focus-button-secondary" onClick={recording.retry}>重试保存录音</button>}
    </div>
  </div>;
}
