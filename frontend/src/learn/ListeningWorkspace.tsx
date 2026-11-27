import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { ApiClientError } from '../api/client';
import { getListeningHistory, getListeningSession, startListeningSession, submitListeningSession, type ListeningHistory, type ListeningSession } from '../api/listening';
import type { WorkspaceId } from '../app-shell/navigation';
import { ListeningTutorialPanel, pauseOtherListeningClips } from './ListeningTutorialPanel';

const SESSION_KEY = 'verbatrail.listening.active.v1';
const DRAFT_KEY = 'verbatrail.listening.draft.v1';
const LEARNER = 'default_learner';
const draftKey = (session: string) => `${DRAFT_KEY}:${session}`;
const tutorialKey = (session: string) => `verbatrail.listening.tutorial.v1:${session}`;

function recall(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}

function remember(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
    return true;
  } catch { return false; }
}

function savedAnswers(session: ListeningSession): Record<string, string> {
  if (session.status === 'completed') return session.answers;
  const stored = recall(draftKey(session.session_id)) ??
    (recall(SESSION_KEY) === session.session_id ? recall(DRAFT_KEY) : null);
  try {
    const decoded = JSON.parse(stored || '{}');
    return Object.fromEntries(session.lesson.questions.flatMap(q =>
      q.options.includes(decoded?.[q.id]) ? [[q.id, decoded[q.id]]] : []));
  } catch { return {}; }
}

export function ListeningWorkspace({ onNavigate }: { onNavigate: (workspace: WorkspaceId) => void }) {
  const [session, setSession] = useState<ListeningSession | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [history, setHistory] = useState<ListeningHistory[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [audioError, setAudioError] = useState('');
  const [tutorial, setTutorial] = useState<string | null>(null);
  const [draftWarning, setDraftWarning] = useState(false);
  const audio = useRef<HTMLAudioElement>(null);
  const loadHistory = useCallback(() => { void getListeningHistory().then(setHistory).catch(() => setHistory([])); }, []);
  const showSession = useCallback((data: ListeningSession) => {
    const restored = savedAnswers(data);
    // Move the one existing browser draft to its session-specific key before changing the active session.
    if (recall(SESSION_KEY) === data.session_id && recall(DRAFT_KEY)) {
      if (data.status === 'completed' || recall(draftKey(data.session_id))
          || remember(draftKey(data.session_id), JSON.stringify(restored))) remember(DRAFT_KEY, null);
    }
    setSession(data);
    setAnswers(restored);
    setTutorial(recall(tutorialKey(data.session_id)));
    setDraftWarning(false);
    setAudioError('');
    remember(SESSION_KEY, data.session_id);
  }, []);
  const openHistory = useCallback(async (id: string) => {
    setBusy(true);
    setError('');
    try { showSession(await getListeningSession(id)); }
    catch (e) { setError(e instanceof Error ? e.message : '无法恢复这次练习。'); }
    finally { setBusy(false); }
  }, [showSession]);
  useEffect(() => {
    loadHistory();
    const saved = recall(SESSION_KEY);
    if (!saved) return;
    let current = true;
    setBusy(true);
    void getListeningSession(saved).then(data => { if (current) showSession(data); })
      .catch((reason: Error) => { if (current) setError(reason.message); })
      .finally(() => { if (current) setBusy(false); });
    return () => { current = false; };
  }, [loadHistory, showSession]);
  const begin = async () => {
    setBusy(true);
    setError('');
    try { showSession(await startListeningSession(LEARNER)); loadHistory(); }
    catch (e) { setError(e instanceof Error ? e.message : '无法开始练习。'); }
    finally { setBusy(false); }
  };
  const setAnswer = (id: string, value: string) => {
    if (!session) return;
    const next = { ...answers, [id]: value };
    setAnswers(next);
    setDraftWarning(!remember(draftKey(session.session_id), JSON.stringify(next)));
  };
  const submit = async () => {
    if (!session || session.status === 'completed') return;
    setBusy(true);
    setError('');
    try {
      const data = await submitListeningSession(session.session_id, answers, `listen-${session.session_id}`);
      showSession(data);
      remember(draftKey(session.session_id), null);
      loadHistory();
    } catch (e) {
      setError(e instanceof ApiClientError ? `${e.code} · ${e.message}` : '提交失败，请检查连接后重试。');
      if (e instanceof ApiClientError && (e.retryable || e.status === 409)) {
        try {
          const saved = await getListeningSession(session.session_id);
          if (saved.status === 'completed') { showSession(saved); setError(''); loadHistory(); }
        } catch { /* Keep answers available for retry. */ }
      }
    } finally { setBusy(false); }
  };
  const openTutorial = (id: string | null) => {
    if (!session) return;
    audio.current?.pause();
    setTutorial(id);
    remember(tutorialKey(session.session_id), id);
    if (id === null && tutorial) requestAnimationFrame(() => document.getElementById(`listening-revisit-${tutorial}`)?.focus());
  };
  const jumpTo = async (seconds: number) => { if (!audio.current) return; audio.current.currentTime = seconds; try { await audio.current.play(); } catch { setAudioError('浏览器未能播放音频，请检查音频文件或设备设置。'); } };
  const completed = session?.status === 'completed';
  const allAnswered = !!session && session.lesson.questions.every(q => !!answers[q.id]);
  return <main className="learn-page listening-page">
    <button className="focus-button-quiet learn-back-link" type="button" onClick={() => onNavigate('home')}>← 返回 Learn</button>
    <header className="focus-page-header"><span className="focus-state-tag learn-status-implemented">可练习 · 原创试用练习</span><h1 className="focus-page-title">Listening · 听力</h1><p className="focus-page-subtitle">第一套有限范围的原创 IELTS 风格听力练习。练习成绩仅描述本次作答。</p></header>
    {!session && <section className="focus-card focus-card-quiet listening-intro"><p>生活场景 · 学习技能讲座安排 · 约 64 秒 · 5 道选择题</p><p>先完整聆听，再作答。提交前不会显示答案或听力转写。</p><button type="button" className="wb-btn primary" onClick={() => void begin()} disabled={busy}>{busy ? '正在准备…' : '开始练习'}</button></section>}
    {error && <p role="alert" className="wb-alert danger">{error}</p>}
    {session && <>
      <section className="focus-card focus-card-quiet listening-audio" aria-label="听力音频播放器">
        <div><h2>{session.lesson.title}</h2><p>{session.lesson.scenario}</p></div>
        <audio ref={audio} controls preload="metadata" src={session.lesson.audio_url} aria-label="英语听力音频"
          onPlay={pauseOtherListeningClips} onCanPlay={() => setAudioError('')}
          onError={() => setAudioError('音频文件无法加载。请重试；如果问题持续，请返回后再进入练习。')} />
        <p className="listening-audio-note">{session.lesson.audio_source}</p>
        {audioError && <p role="alert" className="wb-alert danger">{audioError}</p>}
      </section>
      <section className="listening-questions" aria-label="听力题目">{session.lesson.questions.map(q => {
        const result = session.results?.find(item => item.question.id === q.id);
        return <Fragment key={q.id}>
          <fieldset className="focus-card focus-card-quiet listening-question">
            <legend lang="en">{q.number}. {q.prompt}</legend>
            {q.options.map(option => <label key={option} className="listening-option" lang="en">
              <input type="radio" name={q.id} value={option} checked={answers[q.id] === option}
                disabled={completed || busy} onChange={() => setAnswer(q.id, option)} /><span>{option}</span>
            </label>)}
            {result && <div className="listening-result">
              <strong>{result.is_correct ? '回答正确' : `你的答案：${result.submitted_answer}`}</strong>
              <p>答案：{q.correct_answer}。{q.explanation}</p>
              <button type="button" className="focus-button-quiet" onClick={() => void jumpTo(q.start_seconds ?? 0)}>
                ↗ 听取 {q.start_seconds}–{q.end_seconds} 秒片段
              </button>
              {!result.is_correct && <button type="button" id={`listening-revisit-${q.id}`} className="wb-btn"
                disabled={busy} aria-expanded={tutorial === q.id} onClick={() => openTutorial(tutorial === q.id ? null : q.id)}>
                {tutorial === q.id ? '收起错题教学' : '进入错题教学'}
              </button>}
            </div>}
          </fieldset>
          {result && !result.is_correct && tutorial === q.id &&
            <ListeningTutorialPanel key={`${session.session_id}:${q.id}`}
              sessionId={session.session_id} questionId={q.id} onClose={() => openTutorial(null)} />}
        </Fragment>;
      })}</section>
      {!completed ? <div className="listening-submit">
        <p aria-live="polite">{draftWarning ? '无法保存本地草稿，请在离开前提交作答。' : '草稿会保存在此浏览器，并在恢复本次练习时还原。'}</p>
        <button className="wb-btn primary" type="button" disabled={busy || !allAnswered} onClick={() => void submit()}>{busy ? '正在评分…' : '提交并查看结果'}</button>
      </div> : <section className="focus-card focus-card-quiet listening-score">
        <h2>本次结果：{session.score} / {session.lesson.questions.length}</h2><p>{session.assessment_note}</p>
        <p>评价来源：服务端规则校验 · {session.lesson.evaluation_rule_version}</p>
        <button type="button" className="wb-btn primary" disabled={busy} onClick={() => {
          setSession(null); setAnswers({}); setTutorial(null); remember(SESSION_KEY, null);
        }}>再做一次</button>
      </section>}</>}
    <section className="listening-history"><h2>学习历史</h2>{history.length ? <ul>{history.slice(0, 8).map(item => <li key={item.session_id}>
      <button type="button" className="focus-button-quiet" disabled={busy || item.session_id === session?.session_id}
        onClick={() => void openHistory(item.session_id)}>
        {new Date(item.started_at).toLocaleString()} · {item.status === 'completed' ? `本次成绩 ${item.score}/5` : '进行中'}
        {item.session_id === session?.session_id ? ' · 当前练习' : ' · 打开记录'}
      </button>
    </li>)}</ul> : <p>完成一次练习后，结果会保存在共享学习历史中。</p>}</section>
  </main>;
}
