import { useEffect, useRef, useState } from 'react';
import {
  completeSpeaking, deleteSpeakingPractice, getSpeakingPractices, getSpeakingPrompts,
  type SpeakingPractice, type SpeakingPrompt,
} from '../api/speaking';
import type { WorkspaceId } from '../app-shell/navigation';
import {
  deleteRecording, listRecordings, listSpeakingRuns, listSpeakingTutorials,
  saveRecording, saveSpeakingRun, saveSpeakingTutorial, type LocalRecording,
} from './speakingStorage';
import { SPEAKING_TUTOR_VERSION, type SpeakingTake, type TutorRecord } from './speakingTutorModel';
import {
  advanceSpeakingRun, planSpeakingRun, promptKey, recordingPromptKey, SPEAKING_RUN_VERSION,
  type SpeakingMode, type SpeakingRun, type SpeakingStep,
} from './speakingPractice';
import { SpeakingPlayback } from './SpeakingTranscriptPanel';
import { SpeakingTutor } from './SpeakingTutor';
import { SpeakingCatalogue, type SpeakingProgress } from './SpeakingCatalogue';
import { SpeakingRunPanel } from './SpeakingRunPanel';
import './speaking.css';

const LEARNER = 'default_learner';
const ACTIVE_TUTORIAL = 'verbatrail.speaking.active-tutorial.v1';
const ACTIVE_RUN = 'verbatrail.speaking.active-run.v1';
const CHECKS = [
  ['direct', '我是否直接回答了问题？'], ['detail', '我是否提供了具体信息或例子？'],
  ['pauses', '我是否留意了明显的长时间停顿？'], ['improvement', '第二次表达有哪些改善？'],
] as const;

function recall(key: string) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function remember(key: string, value: string | null) {
  try { value ? localStorage.setItem(key, value) : localStorage.removeItem(key); }
  catch { /* The saved record can still be reopened from local history. */ }
}

export function SpeakingWorkspace({ onNavigate }: { onNavigate: (workspace: WorkspaceId) => void }) {
  const [catalogue, setCatalogue] = useState<SpeakingPrompt[]>([]);
  const [catalogueError, setCatalogueError] = useState(false);
  const [local, setLocal] = useState<LocalRecording[]>([]);
  const [tutorials, setTutorials] = useState<TutorRecord[]>([]);
  const [runs, setRuns] = useState<SpeakingRun[]>([]);
  const [remote, setRemote] = useState<SpeakingPractice[]>([]);
  const [runId, setRunId] = useState(() => recall(ACTIVE_RUN));
  const [tutorId, setTutorId] = useState(() => recall(ACTIVE_TUTORIAL));
  const [checks, setChecks] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [captureBusy, setCaptureBusy] = useState(false);
  const [tutorBusy, setTutorBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [storageReady, setStorageReady] = useState(false);
  const mounted = useRef(false);
  const inFlight = useRef(false);

  const activeRun = runs.find(run => run.id === runId && run.version === SPEAKING_RUN_VERSION);
  const activeRecording = local.find(item => item.metadata.recording_id === tutorId);
  const activeTutor = tutorials.find(item => item.recordingId === tutorId && item.version === SPEAKING_TUTOR_VERSION);
  const blocked = busy || captureBusy || tutorBusy;

  async function loadCatalogue() {
    setCatalogueError(false);
    try {
      const rows = await getSpeakingPrompts();
      if (mounted.current) setCatalogue(rows);
    } catch { if (mounted.current) setCatalogueError(true); }
  }

  async function refreshLocal() {
    const [recordings, lessons, sequences] = await Promise.all([
      listRecordings(LEARNER), listSpeakingTutorials(LEARNER), listSpeakingRuns(LEARNER),
    ]);
    if (mounted.current) {
      setLocal(recordings.sort((a, b) => b.metadata.recorded_at.localeCompare(a.metadata.recorded_at)));
      setTutorials(lessons);
      setRuns(sequences.filter(run => run.version === SPEAKING_RUN_VERSION)
        .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)));
      setStorageReady(true);
    }
  }

  async function refreshRemote() {
    const rows = await getSpeakingPractices(LEARNER);
    if (mounted.current) setRemote(rows);
  }

  useEffect(() => {
    mounted.current = true;
    void loadCatalogue();
    void refreshLocal().catch(() => { if (mounted.current) setError('无法读取本地练习存储。'); });
    void refreshRemote().catch(() => { if (mounted.current) setError('共享历史暂不可用，本机练习仍可使用。'); });
    return () => { mounted.current = false; };
  }, []);

  async function write(action: () => Promise<void>, failure: string) {
    if (inFlight.current) throw new Error('A Speaking write is already in progress');
    inFlight.current = true;
    setBusy(true);
    setError('');
    try { await action(); }
    catch (cause) { setError(failure); throw cause; }
    finally { inFlight.current = false; setBusy(false); }
  }

  function selectTutor(id: string | null) {
    setTutorId(id);
    remember(ACTIVE_TUTORIAL, id);
  }

  function selectRun(id: string | null) {
    selectTutor(null);
    setRunId(id);
    remember(ACTIVE_RUN, id);
    setMessage('');
    setError('');
    window.scrollTo(0, 0);
  }

  function replaceRun(run: SpeakingRun) {
    setRuns(entries => [run, ...entries.filter(item => item.id !== run.id)]);
  }

  function replaceTutor(value: TutorRecord) {
    setTutorials(entries => [
      ...entries.filter(item => item.recordingId !== value.recordingId || item.version !== value.version), value,
    ]);
  }

  async function openTutor(item: LocalRecording, source?: SpeakingPrompt) {
    const id = item.metadata.recording_id;
    try {
      await write(async () => {
        const entries = await listSpeakingTutorials(LEARNER);
        let tutor = entries.find(entry => entry.recordingId === id && entry.version === SPEAKING_TUTOR_VERSION);
        if (!tutor) {
          const key = recordingPromptKey(item.metadata);
          const prompt = source ?? (activeRun?.steps.find(step => step.recordingId === id)?.prompt
            ?? catalogue.find(row => promptKey(row) === key));
          if (!prompt || promptKey(prompt) !== key) throw new Error('Missing authored question version');
          tutor = {
            recordingId: id, learnerId: LEARNER, version: SPEAKING_TUTOR_VERSION, revision: 1,
            promptVersion: prompt.version, prompt: {
              id: prompt.id, text: prompt.text, kind: prompt.kind, part: prompt.part, topic: prompt.topic,
              cues: prompt.cue_points, discussionFocus: prompt.discussion_focus,
            },
            initial: {},
          };
          await saveSpeakingTutorial(tutor);
        }
        replaceTutor(tutor);
        selectTutor(id);
        requestAnimationFrame(() => document.getElementById('speaking-tutor-title')?.scrollIntoView({ block: 'start' }));
      }, '无法打开本机教学。请检查录音与题目版本，或重新打开记录。');
    } catch { /* The recording remains available. */ }
  }

  async function startRun(mode: SpeakingMode, selected: SpeakingPrompt) {
    const plan = planSpeakingRun(catalogue, mode, selected);
    if (!plan.length) { setError('所选主题的题目组不完整。'); return; }
    const run: SpeakingRun = {
      id: crypto.randomUUID(), learnerId: LEARNER, version: SPEAKING_RUN_VERSION, revision: 1,
      mode, steps: plan.map(prompt => ({ prompt })), cursor: 0, updatedAt: new Date().toISOString(),
    };
    try {
      await write(async () => {
        await saveSpeakingRun(run);
        replaceRun(run);
        selectRun(run.id);
      }, '练习轮次未保存，请重试。');
    } catch { /* No local practice was opened. */ }
  }

  function changeStep(run: SpeakingRun, step: SpeakingStep): SpeakingRun {
    return { ...run, steps: run.steps.map((item, index) => index === run.cursor ? step : item) };
  }

  async function persistRun(run: SpeakingRun, recording?: LocalRecording) {
    const next = { ...run, revision: run.revision + 1, updatedAt: new Date().toISOString() };
    await write(async () => {
      await saveSpeakingRun(next, recording);
      replaceRun(next);
      if (recording) setLocal(items => [recording, ...items]);
    }, '轮次进度未保存。若已在另一窗口更新，请返回题库重新打开。');
  }

  function prepare(run: SpeakingRun) {
    const step = run.steps[run.cursor];
    if (step.prompt.part !== 2 || step.prepEndsAt !== undefined) return;
    const prepEndsAt = Date.now() + (step.prompt.preparation_seconds ?? 60) * 1000;
    void persistRun(changeStep(run, { ...step, prepEndsAt })).catch(() => undefined);
  }

  async function saveCapture(run: SpeakingRun, take: SpeakingTake) {
    const step = run.steps[run.cursor];
    const prompt = step.prompt;
    if (prompt.part === 2 && (!step.prepEndsAt || Date.now() < step.prepEndsAt)) throw new Error('Preparation still active');
    const item: LocalRecording = {
      blob: take.blob, pending: false,
      metadata: {
        learner_id: LEARNER, recording_id: take.id, prompt_id: prompt.id, prompt_version: prompt.version,
        duration_seconds: take.seconds, recorded_at: take.recordedAt, self_check: [],
      },
    };
    await persistRun(changeStep(run, { ...step, recordingId: take.id }), item);
    setMessage('录音已保存到此浏览器。');
    if (run.steps.length === 1 && window.verbaTrailSpeech) await openTutor(item, prompt);
  }

  function nextQuestion(run: SpeakingRun) {
    const next = advanceSpeakingRun(run, new Date().toISOString());
    if (next === run) return;
    void persistRun(next).then(() => { selectTutor(null); setMessage(''); window.scrollTo(0, 0); }).catch(() => undefined);
  }

  async function complete(item: LocalRecording) {
    try {
      await write(async () => {
        const pending = item.pending ? item : { ...item, pending: true, metadata: { ...item.metadata, self_check: checks } };
        await saveRecording(pending);
        await refreshLocal();
        await completeSpeaking(pending.metadata);
        await saveRecording({ ...pending, pending: false });
        await refreshLocal();
        await refreshRemote();
        setMessage('练习元数据已保存到学习历史。录音及教学进度保存在本机。');
      }, '练习记录未确认。录音保留在本地，请重试完成练习。');
    } catch { /* The exact pending request is saved next to the recording. */ }
  }

  async function removeLocal(item: LocalRecording) {
    try {
      await write(async () => {
        const id = item.metadata.recording_id;
        await deleteRecording(id);
        if (tutorId === id) selectTutor(null);
        await refreshLocal();
        setMessage('本地录音已删除，关联的教学记录也已移除。');
      }, '删除本地录音失败，请重试。');
    } catch { /* The original remains available on transaction failure. */ }
  }

  async function removeHistory(id: string) {
    try {
      await write(async () => {
        await deleteSpeakingPractice(id, LEARNER);
        await refreshRemote();
        setMessage('练习历史记录已删除。');
      }, '无法删除练习历史，请检查连接后重试。');
    } catch { /* Retain the displayed record. */ }
  }

  const progress = new Map<string, SpeakingProgress>();
  for (const run of runs) {
    const current = promptKey(run.steps[run.cursor].prompt);
    if (!run.completedAt && !progress.has(current)) progress.set(current, 'active');
    for (const step of run.steps) if (step.recordingId) progress.set(promptKey(step.prompt), 'recorded');
  }
  for (const item of remote) progress.set(recordingPromptKey(item), 'recorded');
  for (const item of local) {
    const trained = tutorials.some(tutor => tutor.recordingId === item.metadata.recording_id && tutor.transfer?.take?.transcript.review);
    const key = recordingPromptKey(item.metadata);
    if (trained || progress.get(key) !== 'trained') progress.set(key, trained ? 'trained' : 'recorded');
  }

  const visible = activeRun ? local.filter(item => activeRun.steps.some(step => step.recordingId === item.metadata.recording_id)) : local;
  return <div className="learn-page speaking-page">
    <button className="focus-button-quiet learn-back-link" disabled={blocked} onClick={() => onNavigate('home')}>← 返回 Learn</button>
    <header className="focus-page-header">
      <h1 className="focus-page-title" data-workspace-heading tabIndex={-1}>Speaking · 口语</h1>
      <p>选择原创问题，单题练习或按 Part 1–3 连续练习。录音和教学记录保存在本机档案。</p>
    </header>
    {error && <div role="alert" className="focus-notice danger">{error}
      {!storageReady && <button className="focus-button-secondary" onClick={() => void refreshLocal().catch(() => setError('本地存储仍不可用。'))}>重试本地存储</button>}
    </div>}
    {message && <p role="status" className="focus-notice neutral">{message}</p>}
    {!storageReady && !error && <p role="status">正在恢复本机练习…</p>}
    {activeRun ? <SpeakingRunPanel run={activeRun} recordings={visible} disabled={blocked} onBusyChange={setCaptureBusy}
      onPrepare={() => prepare(activeRun)} onCapture={take => saveCapture(activeRun, take)} onNext={() => nextQuestion(activeRun)}
      onTutor={item => void openTutor(item)} onBrowse={() => selectRun(null)}
      onAudioError={() => setError('无法播放这段本机录音。')} />
      : <>
        {catalogueError && <p role="alert" className="focus-notice danger">暂时无法读取题库。 <button type="button"
          className="focus-button-quiet" onClick={() => void loadCatalogue()}>重新加载题库</button></p>}
        {!catalogue.length && !catalogueError && <p role="status">正在读取原创口语题库…</p>}
        {!activeTutor && <SpeakingCatalogue catalogue={catalogue} runs={runs} progress={progress} disabled={blocked || !storageReady}
          onStart={(mode, prompt) => void startRun(mode, prompt)} onOpen={run => selectRun(run.id)} />}
      </>}
    {activeRecording && activeTutor && <SpeakingTutor key={activeTutor.recordingId} record={activeTutor} blob={activeRecording.blob}
      onUpdate={replaceTutor} onClose={() => selectTutor(null)} onBusyChange={setTutorBusy} />}
    <details className="focus-card speaking-card">
      <summary>自主检查</summary>
      {CHECKS.map(([id, label]) => <label className="speaking-check" key={id}><input type="checkbox" checked={checks.includes(id)}
        onChange={event => setChecks(value => event.target.checked ? [...value, id] : value.filter(item => item !== id))} /> {label}</label>)}
    </details>
    <section className="focus-card speaking-card" aria-labelledby="speaking-recordings-title">
      <h2 id="speaking-recordings-title">录音版本</h2>
      {!visible.length && <p>还没有本机录音。</p>}
      {visible.map(item => {
        const id = item.metadata.recording_id;
        const key = recordingPromptKey(item.metadata);
        const lesson = tutorials.find(entry => entry.recordingId === id && entry.version === SPEAKING_TUTOR_VERSION);
        const prompt = activeRun?.steps.find(step => step.recordingId === id)?.prompt ?? catalogue.find(row => promptKey(row) === key);
        const saved = remote.some(entry => entry.recording_id === id);
        return <article className="speaking-recording" key={id}>
          <h3 lang="en">{lesson?.prompt.text ?? prompt?.text ?? item.metadata.prompt_id}</h3>
          <p>{new Date(item.metadata.recorded_at).toLocaleString()} · {item.metadata.duration_seconds.toFixed(1)} 秒
            {lesson?.transfer?.take?.transcript.review ? ' · 已完成独立迁移' : lesson ? ' · 教学进行中' : ''}</p>
          <SpeakingPlayback blob={item.blob} onError={() => setError('无法播放这段本机录音。')} />
          <div className="focus-actions">
            <button className="focus-button-secondary" disabled={blocked || tutorId === id}
              onClick={() => void openTutor(item, prompt)}>{lesson ? '打开口语教学记录' : '开始口语教学'}</button>
            <button className="focus-button-secondary" disabled={blocked || saved} onClick={() => void complete(item)}>
              {saved ? '练习已记录' : item.pending ? '重试完成练习' : '完成练习'}
            </button>
            {!activeRun && <button className="focus-button-quiet" disabled={blocked} onClick={() => void removeLocal(item)}>删除本地录音</button>}
          </div>
        </article>;
      })}
    </section>
    {!activeRun && <section className="focus-card speaking-card">
      <h2>共享练习历史</h2><p>共享历史保存练习元数据，逐字稿和教学保存在录音的本机档案。</p>
      {remote.map(item => {
        const available = local.some(entry => entry.metadata.recording_id === item.recording_id);
        return <article className="speaking-recording" key={item.recording_id}>
          <p lang="en">{item.prompt_text}</p>
          <p>{new Date(item.recorded_at).toLocaleString()} · {item.duration_seconds.toFixed(1)} 秒 · {available ? '录音仅本地可用' : '本地录音不可用'}</p>
          <button className="focus-button-quiet" disabled={blocked} onClick={() => void removeHistory(item.recording_id)}>删除历史记录</button>
        </article>;
      })}
      <button className="focus-button-quiet" disabled={blocked} onClick={() => onNavigate('profile')}>查看共享学习历史 →</button>
    </section>}
  </div>;
}
