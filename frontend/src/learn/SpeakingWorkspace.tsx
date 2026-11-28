import { useEffect, useRef, useState } from 'react';
import {
  completeSpeaking, deleteSpeakingPractice, getSpeakingPractices, getSpeakingPrompts,
  type SpeakingPractice, type SpeakingPrompt,
} from '../api/speaking';
import type { WorkspaceId } from '../app-shell/navigation';
import {
  deleteRecording, listRecordings, listSpeakingTutorials, saveRecording, saveSpeakingTutorial, type LocalRecording,
} from './speakingStorage';
import { INITIAL_KIND, SPEAKING_TUTOR_VERSION, type SpeakingTake, type TutorRecord } from './speakingTutorModel';
import { SpeakingPlayback } from './SpeakingTranscriptPanel';
import { SpeakingTutor } from './SpeakingTutor';
import { useSpeakingRecorder } from './useSpeakingRecorder';
import './speaking.css';

const LEARNER = 'default_learner';
const ACTIVE_TUTORIAL = 'verbatrail.speaking.active-tutorial.v1';
const CHECKS = [
  ['direct', '我是否直接回答了问题？'],
  ['detail', '我是否提供了具体信息或例子？'],
  ['pauses', '我是否留意了明显的长时间停顿？'],
  ['improvement', '第二次表达有哪些改善？'],
] as const;

export function SpeakingWorkspace({ onNavigate }: { onNavigate: (workspace: WorkspaceId) => void }) {
  const [prompts, setPrompts] = useState<SpeakingPrompt[]>([]);
  const [selected, setSelected] = useState('');
  const [local, setLocal] = useState<LocalRecording[]>([]);
  const [tutorials, setTutorials] = useState<TutorRecord[]>([]);
  const [activeId, setActiveId] = useState(() => {
    try { return localStorage.getItem(ACTIVE_TUTORIAL); } catch { return null; }
  });
  const [remote, setRemote] = useState<SpeakingPractice[]>([]);
  const [checks, setChecks] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [storageReady, setStorageReady] = useState(false);
  const mounted = useRef(false);
  const recording = useSpeakingRecorder();

  const activeRecording = local.find(item => item.metadata.recording_id === activeId);
  const activeTutor = tutorials.find(item => item.recordingId === activeId && item.version === SPEAKING_TUTOR_VERSION);
  const prompt = prompts.find(item => item.id === activeRecording?.metadata.prompt_id)
    ?? prompts.find(item => item.id === selected) ?? prompts[0];

  function remember(id: string | null) {
    setActiveId(id);
    try {
      if (id) localStorage.setItem(ACTIVE_TUTORIAL, id);
      else localStorage.removeItem(ACTIVE_TUTORIAL);
    } catch { /* The saved local recording can still be reopened from the list. */ }
  }

  async function refreshLocal() {
    const [items, lessons] = await Promise.all([listRecordings(LEARNER), listSpeakingTutorials(LEARNER)]);
    if (mounted.current) {
      setLocal(items.sort((a, b) => b.metadata.recorded_at.localeCompare(a.metadata.recorded_at)));
      setTutorials(lessons);
      setStorageReady(true);
    }
  }

  async function refreshRemote() {
    const items = await getSpeakingPractices(LEARNER);
    if (mounted.current) setRemote(items);
  }

  useEffect(() => {
    mounted.current = true;
    void getSpeakingPrompts().then(items => { if (mounted.current) setPrompts(items); })
      .catch(() => { if (mounted.current) setError('无法加载题目，请检查连接后重新进入。'); });
    void refreshLocal().catch(() => { if (mounted.current) setError('无法读取本地录音存储，请检查浏览器设置。'); });
    void refreshRemote().catch(() => { if (mounted.current) setError('无法读取服务端练习记录，本地录音仍可使用。'); });
    return () => { mounted.current = false; };
  }, []);

  function replaceTutor(value: TutorRecord) {
    setTutorials(entries => [
      ...entries.filter(item => item.recordingId !== value.recordingId || item.version !== value.version), value,
    ]);
  }

  async function openTutor(item: LocalRecording, source: SpeakingPrompt) {
    setError('');
    setBusy(true);
    const id = item.metadata.recording_id;
    try {
      const entries = await listSpeakingTutorials(LEARNER);
      let tutor = entries.find(entry => entry.recordingId === id && entry.version === SPEAKING_TUTOR_VERSION);
      if (!tutor) {
        const kind = INITIAL_KIND[source.id];
        if (!kind || source.version !== item.metadata.prompt_version) {
          setError('这段录音的题目版本当前不可用于自适应教学。');
          return;
        }
        tutor = {
          recordingId: id, learnerId: LEARNER, version: SPEAKING_TUTOR_VERSION, revision: 1,
          promptVersion: source.version, prompt: { id: source.id, text: source.text, kind }, initial: {},
        };
        await saveSpeakingTutorial(tutor);
      }
      replaceTutor(tutor);
      setSelected(source.id);
      remember(id);
    } catch { setError('无法打开本地教学记录，请重试。'); }
    finally { setBusy(false); }
  }

  async function saveInitial(take: SpeakingTake, source: SpeakingPrompt) {
    const item: LocalRecording = {
      blob: take.blob, pending: false,
      metadata: {
        learner_id: LEARNER, recording_id: take.id, prompt_id: source.id,
        prompt_version: source.version, duration_seconds: take.seconds, recorded_at: take.recordedAt,
        self_check: [],
      },
    };
    await saveRecording(item);
    await refreshLocal();
    setMessage('录音已保存到此浏览器。');
    if (window.verbaTrailSpeech) await openTutor(item, source);
  }

  async function complete(item: LocalRecording) {
    setBusy(true);
    setError('');
    try {
      // Save the exact request before sending, so a lost response can be retried safely.
      const pending = item.pending ? item : { ...item, pending: true, metadata: { ...item.metadata, self_check: checks } };
      await saveRecording(pending);
      await refreshLocal();
      await completeSpeaking(pending.metadata);
      await saveRecording({ ...pending, pending: false });
      await refreshLocal();
      await refreshRemote();
      setMessage('练习元数据已保存到学习历史。录音及教学进度保存在本机。');
    } catch { setError('练习记录未确认。录音保留在本地，请重试完成练习。'); }
    finally { setBusy(false); }
  }

  async function removeLocal(item: LocalRecording) {
    setBusy(true);
    try {
      await deleteRecording(item.metadata.recording_id);
      if (activeId === item.metadata.recording_id) remember(null);
      await refreshLocal();
      setMessage('本地录音已删除，关联的教学记录也已移除。');
    } catch { setError('删除本地录音失败，请重试。'); }
    finally { setBusy(false); }
  }

  async function removeHistory(id: string) {
    setBusy(true);
    try {
      await deleteSpeakingPractice(id, LEARNER);
      await refreshRemote();
      setMessage('练习历史记录已删除。');
    } catch { setError('无法删除练习历史，请检查连接后重试。'); }
    finally { setBusy(false); }
  }

  const visible = local.filter(item => item.metadata.prompt_id === prompt?.id);
  return <div className="learn-page speaking-page">
    <button className="focus-button-quiet learn-back-link" onClick={() => onNavigate('home')}>← 返回 Learn</button>
    <header className="focus-page-header">
      <p className="focus-eyebrow">IELTS SPEAKING · PART 1</p>
      <h1 className="focus-page-title" data-workspace-heading tabIndex={-1}>Speaking · 口语</h1>
      <p>选择一道原创问题，录制约 30 秒，然后核对逐字稿、重述并在新问题中练习。</p>
      <p>录音和教学记录保存在本机的当前档案中。</p>
    </header>
    {(error || recording.error) && <div role="alert" className="focus-notice danger">{error || recording.error}
      {recording.pending && <button className="focus-button-secondary" onClick={recording.retry}>重试保存录音</button>}
      {!storageReady && <button className="focus-button-secondary" onClick={() => void refreshLocal().catch(() => setError('本地存储仍不可用。'))}>重试本地存储</button>}
    </div>}
    {message && <p role="status" className="focus-notice neutral">{message}</p>}
    <section className="focus-card speaking-card">
      <label htmlFor="speaking-prompt">选择问题</label>
      <select id="speaking-prompt" value={prompt?.id ?? ''} disabled={recording.status !== 'idle' || busy}
        onChange={event => { setSelected(event.target.value); remember(null); }}>
        {prompts.map((item, index) => <option key={item.id} value={item.id}>问题 {index + 1}</option>)}
      </select>
      {prompt && <><p className="focus-eyebrow">PART {prompt.part} · 建议 {prompt.suggested_seconds} 秒</p>
        <h2 lang="en">{prompt.text}</h2></>}
      <p aria-live="polite">{recording.status === 'starting' ? '等待麦克风权限…' : recording.status === 'recording'
        ? '正在录音 · ' + recording.seconds + ' 秒' : recording.status === 'saving' ? '正在保存录音…' : '麦克风未录音'}</p>
      <div className="focus-actions">
        <button className="focus-button" disabled={recording.status !== 'idle' || busy || !prompt || !storageReady || recording.pending}
          onClick={() => { if (prompt) { setMessage(''); setError(''); void recording.start(take => saveInitial(take, prompt)); } }}>开始录音</button>
        <button className="focus-button-secondary" disabled={recording.status !== 'recording'} onClick={recording.stop}>停止录音</button>
      </div>
    </section>
    {activeRecording && activeTutor && <SpeakingTutor key={activeTutor.recordingId} record={activeTutor} blob={activeRecording.blob}
      onUpdate={replaceTutor} onClose={() => remember(null)} />}
    <details className="focus-card speaking-card">
      <summary>自主检查</summary>
      {CHECKS.map(([id, label]) => <label className="speaking-check" key={id}><input type="checkbox" checked={checks.includes(id)}
        onChange={event => setChecks(value => event.target.checked ? [...value, id] : value.filter(item => item !== id))} /> {label}</label>)}
    </details>
    <section className="focus-card speaking-card">
      <h2>录音版本</h2>
      {!visible.length && <p>当前问题还没有本地录音。</p>}
      {visible.map((item, index) => {
        const id = item.metadata.recording_id;
        const saved = remote.some(entry => entry.recording_id === id);
        const lesson = tutorials.find(entry => entry.recordingId === id && entry.version === SPEAKING_TUTOR_VERSION);
        return <article className="speaking-recording" key={id}>
          <h3>版本 {visible.length - index}</h3>
          <p>{new Date(item.metadata.recorded_at).toLocaleString()} · {item.metadata.duration_seconds.toFixed(1)} 秒
            {lesson?.transfer?.take?.transcript.review ? ' · 已完成独立迁移' : lesson ? ' · 教学进行中' : ''}</p>
          <SpeakingPlayback blob={item.blob} onError={() => setError('无法播放此录音，浏览器可能不支持该格式或文件已损坏。')} />
          <div className="focus-actions">
            <button className="focus-button-secondary" disabled={busy || activeId === id}
              onClick={() => { if (prompt) void openTutor(item, prompt); }}>
              {lesson ? '打开口语教学记录' : '开始口语教学'}
            </button>
            <button className="focus-button-secondary" disabled={busy || saved} onClick={() => void complete(item)}>
              {saved ? '练习已记录' : item.pending ? '重试完成练习' : '完成练习'}
            </button>
            <button className="focus-button-quiet" disabled={busy} onClick={() => void removeLocal(item)}>删除本地录音</button>
          </div>
        </article>;
      })}
    </section>
    <section className="focus-card speaking-card">
      <h2>练习历史</h2><p>共享历史保存练习元数据，逐字稿及教学保存在录音的本机档案。</p>
      {remote.map(item => {
        const available = local.some(entry => entry.metadata.recording_id === item.recording_id);
        return <article className="speaking-recording" key={item.recording_id}>
          <p lang="en">{item.prompt_text}</p>
          <p>{new Date(item.recorded_at).toLocaleString()} · {item.duration_seconds.toFixed(1)} 秒 · {available ? '录音仅本地可用' : '本地录音不可用'}</p>
          <button className="focus-button-quiet" disabled={busy} onClick={() => void removeHistory(item.recording_id)}>删除历史记录</button>
        </article>;
      })}
      <button className="focus-button-quiet" onClick={() => onNavigate('profile')}>查看共享学习历史 →</button>
    </section>
  </div>;
}
