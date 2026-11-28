import type { LocalRecording } from './speakingStorage';
import { CaptureTake, SpeakingPreparation, SpeakingQuestion } from './SpeakingCapture';
import { SpeakingPlayback } from './SpeakingTranscriptPanel';
import { SPEAKING_MODES, SPEAKING_TOPICS, type SpeakingRun } from './speakingPractice';
import type { SpeakingTake } from './speakingTutorModel';

export function SpeakingRunPanel({ run, recordings, disabled, onBusyChange, onPrepare, onCapture, onNext, onTutor, onBrowse, onAudioError }: {
  run: SpeakingRun;
  recordings: LocalRecording[];
  disabled: boolean;
  onBusyChange: (busy: boolean) => void;
  onPrepare: () => void;
  onCapture: (take: SpeakingTake) => Promise<void>;
  onNext: () => void;
  onTutor: (recording: LocalRecording) => void;
  onBrowse: () => void;
  onAudioError: () => void;
}) {
  const step = run.steps[run.cursor];
  const question = step.prompt;
  const current = recordings.find(item => item.metadata.recording_id === step.recordingId);
  const capture = (ready: boolean) => <CaptureTake label="开始录音" disabled={disabled || !ready}
    maxSeconds={question.part === 2 ? question.suggested_seconds : undefined} onBusyChange={onBusyChange} onCapture={onCapture} />;

  return <section className="focus-card speaking-card" aria-labelledby="speaking-run-title">
    <div className="speaking-tutor-header">
      <h2 id="speaking-run-title">{SPEAKING_MODES[run.mode]}</h2>
      <button type="button" className="focus-button-quiet" disabled={disabled} onClick={onBrowse}>← 返回口语题库</button>
    </div>
    {run.mode === 'mock' && <p className="speaking-item-meta">VerbaTrail 原创训练 · Part 1–3</p>}
    {run.completedAt ? <p role="status">本轮已完成 · {run.steps.length} 题</p> : <>
      <p role="status">第 {run.cursor + 1} / {run.steps.length} 题 · Part {question.part} · {SPEAKING_TOPICS[question.topic]}</p>
      <SpeakingQuestion text={question.text} cues={question.cue_points} />
      {!step.recordingId ? <div key={run.cursor}>
        {question.part === 2
          ? <SpeakingPreparation endsAt={step.prepEndsAt} seconds={question.preparation_seconds ?? 60} disabled={disabled}
              onPrepare={onPrepare}>{capture}</SpeakingPreparation>
          : capture(true)}
      </div> : <>
        {current ? <>
          <SpeakingPlayback blob={current.blob} label="回听本题录音" onError={onAudioError} />
          <button type="button" className="focus-button-secondary" disabled={disabled} onClick={() => onTutor(current)}>打开本题教学</button>
        </> : <p>本题已作答，本机录音已不可用。</p>}
        <button type="button" className="focus-button" disabled={disabled} onClick={onNext}>
          {run.cursor + 1 === run.steps.length ? '完成本轮练习' : '下一题'}
        </button>
      </>}
    </>}
    {(run.completedAt || run.cursor > 0) && <div className="speaking-run-recordings">
      <h3>本轮已有回答</h3>
      <ol>{run.steps.filter(item => item.recordingId && (run.completedAt || item !== step)).map(item => {
        const recording = recordings.find(entry => entry.metadata.recording_id === item.recordingId);
        return <li className="speaking-recording" key={item.recordingId}>
          <p>Part {item.prompt.part} · <span lang="en">{item.prompt.text}</span></p>
          {recording ? <>
            <SpeakingPlayback blob={recording.blob} label={'回听 · ' + item.prompt.text} onError={onAudioError} />
            <button type="button" className="focus-button-secondary" disabled={disabled}
              onClick={() => onTutor(recording)}>打开此回答的教学</button>
          </> : <p>本机录音已不可用。</p>}
        </li>;
      })}</ol>
    </div>}
  </section>;
}
