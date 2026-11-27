import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { ApiClientError } from '../api/client';
import {
  getListeningHistory, getListeningSession, listListeningLessons, startListeningSession, submitListeningSession,
  type ListeningAnswer, type ListeningAnswers, type ListeningCard, type ListeningCategory, type ListeningHistory,
  type ListeningLesson, type ListeningSession,
} from '../api/listening';
import type { WorkspaceId } from '../app-shell/navigation';
import { useApiResource } from '../learning-workspace/useApiResource';
import { formatListeningAnswer, isListeningAnswer, listeningKinds, ListeningAnswerField } from './ListeningAnswerField';
import { ListeningTutorialPanel, pauseOtherListeningClips } from './ListeningTutorialPanel';
import './listening.css';

const ACTIVE_KEY = 'verbatrail.listening.active.v1';
const LEGACY_DRAFT = 'verbatrail.listening.draft.v1';
const LEGACY_VERSION = 'listening-study-group-v1';
const draftKey = ({ lesson, session_id }: ListeningSession) =>
  ['verbatrail.listening.draft.v2', lesson.id, lesson.content_version, session_id].join(':');
const tutorialKey = (session: string) => 'verbatrail.listening.tutorial.v1:' + session;

const categories: Record<ListeningCategory, string> = {
  daily_life: '日常生活对话',
  phone_booking: '电话预约与信息确认',
  campus_discussion: '校园双人讨论',
  public_venue: '公共场所介绍',
  academic_lecture: '学术主题短讲座',
};
const lessonTime = (seconds: number) => Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
const loadCatalogue = (signal: AbortSignal) => Promise.all([listListeningLessons(signal), getListeningHistory(signal)]);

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

function restoreAnswers(session: ListeningSession): ListeningAnswers {
  const currentKey = draftKey(session);
  const oldKeys = session.lesson.content_version === LEGACY_VERSION
    ? [LEGACY_DRAFT + ':' + session.session_id, ...(recall(ACTIVE_KEY) === session.session_id ? [LEGACY_DRAFT] : [])]
    : [];
  if (session.status === 'completed') {
    [currentKey, ...oldKeys].forEach(key => remember(key, null));
    return session.answers;
  }
  const stored = [currentKey, ...oldKeys].map(recall).find(value => value !== null);
  try {
    const decoded = JSON.parse(stored ?? '{}');
    const answers = Object.fromEntries(session.lesson.questions.flatMap(question =>
      isListeningAnswer(question, decoded?.[question.id]) ? [[question.id, decoded[question.id]]] : []));
    if (oldKeys.length && stored && remember(currentKey, JSON.stringify(answers))) {
      oldKeys.forEach(key => remember(key, null));
    }
    return answers;
  } catch { return {}; }
}

function ListeningCatalogue({ cards, history, busy, onStart, onOpen }: {
  cards: ListeningCard[];
  history: ListeningHistory[];
  busy: boolean;
  onStart: (lesson: ListeningCard) => void;
  onOpen: (id: string) => void;
}) {
  const [category, setCategory] = useState('');
  return <>
    <section aria-labelledby="listening-catalogue-title">
      <div className="listening-catalogue-toolbar">
        <h2 id="listening-catalogue-title">原创听力练习</h2>
        <label>场景分类
          <select className="listening-input" value={category} onChange={event => setCategory(event.target.value)}>
            <option value="">全部场景</option>
            {Object.entries(categories).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
      </div>
      <ul className="listening-catalogue">
        {cards.filter(lesson => !category || lesson.category === category).map(lesson => (
          <li key={lesson.id} className="focus-card focus-card-quiet">
            <article aria-labelledby={'listening-card-' + lesson.id}>
              <p className="listening-material-meta">{categories[lesson.category]} · {lessonTime(lesson.duration_seconds)} · {lesson.question_count} 题</p>
              <h3 id={'listening-card-' + lesson.id} lang="en">{lesson.title}</h3>
              <p lang="en">{lesson.scenario}</p>
              <p className="listening-material-meta">{lesson.question_types.map(kind => listeningKinds[kind]).join(' · ')}</p>
              <div className="listening-card-progress">
                {lesson.active_session_id && <span>进行中</span>}
                {lesson.completed_count > 0 && <span>已完成 {lesson.completed_count} 次 · 最近 {lesson.latest_score}/{lesson.question_count}</span>}
                {!lesson.active_session_id && !lesson.completed_count && <span>未开始</span>}
              </div>
              <div className="listening-card-actions">
                <button className="focus-button-secondary" type="button" disabled={busy}
                  onClick={() => lesson.active_session_id ? onOpen(lesson.active_session_id) : onStart(lesson)}>
                  {lesson.active_session_id ? '继续练习' : lesson.completed_count ? '再练一次' : '开始练习'}
                </button>
                {lesson.latest_completed_session_id && <button className="focus-button-quiet" type="button" disabled={busy}
                  onClick={() => onOpen(lesson.latest_completed_session_id!)}>
                  查看最近结果
                </button>}
              </div>
            </article>
          </li>))}
      </ul>
    </section>
    <section className="listening-history" aria-labelledby="listening-history-title">
      <h2 id="listening-history-title">学习历史</h2>
      {history.length ? <ul>{history.map(item => <li key={item.session_id}>
        <button type="button" className="focus-button-quiet" disabled={busy} onClick={() => onOpen(item.session_id)}>
          <span lang="en">{item.title}</span>
          {' · '}{new Date(item.started_at).toLocaleString()} · {item.score === null ? '进行中' : '本次成绩 ' + item.score + '/' + item.question_count} · 打开记录
        </button>
        <small>{item.content_version}</small>
      </li>)}</ul> : <p>开始练习后，进度和提交记录会显示在这里。</p>}
    </section>
  </>;
}

const tutorialUnavailable = {
  word_limit: '超过题目字数限制。请按字数要求复盘，本题暂不提供专项教学。',
  unresolved_fill: '这次填空的错误可能来自拼写、转写或听辨。当前证据无法区分原因，请先回听原题。',
};

export function ListeningWorkspace({ onNavigate }: { onNavigate: (workspace: WorkspaceId) => void }) {
  const [session, setSession] = useState<ListeningSession | null>(null);
  const [answers, setAnswers] = useState<ListeningAnswers>({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(() => !!recall(ACTIVE_KEY));
  const [audioError, setAudioError] = useState('');
  const [tutorial, setTutorial] = useState<string | null>(null);
  const [draftWarning, setDraftWarning] = useState(false);
  const audio = useRef<HTMLAudioElement>(null);
  const clipEnd = useRef<number | null>(null);
  const { state: catalogue, retry: refreshCatalogue } = useApiResource(loadCatalogue);

  const showSession = useCallback((data: ListeningSession) => {
    audio.current?.pause();
    clipEnd.current = null;
    setSession(data);
    setAnswers(restoreAnswers(data));
    const selected = recall(tutorialKey(data.session_id));
    setTutorial(data.results?.some(result => result.question.id === selected && result.tutorial_available) ? selected : null);
    setDraftWarning(false);
    setAudioError('');
    remember(ACTIVE_KEY, data.session_id);
  }, []);

  useEffect(() => {
    const saved = recall(ACTIVE_KEY);
    if (!saved) return;
    const abort = new AbortController();
    void getListeningSession(saved, abort.signal).then(data => {
      if (!abort.signal.aborted) showSession(data);
    }).catch((reason: Error) => {
      if (abort.signal.aborted) return;
      if (reason instanceof ApiClientError && reason.status === 404) remember(ACTIVE_KEY, null);
      setError(reason.message);
    }).finally(() => {
      if (!abort.signal.aborted) setBusy(false);
    });
    return () => abort.abort();
  }, [showSession]);

  const openSession = async (load: () => Promise<ListeningSession>, newSession = false) => {
    setBusy(true);
    setError('');
    try {
      showSession(await load());
      if (newSession) void refreshCatalogue();
      window.scrollTo(0, 0);
      requestAnimationFrame(() => document.getElementById('listening-practice-title')?.focus());
    } catch (e) {
      setError(e instanceof Error ? e.message : '无法打开这次练习。');
      if (e instanceof ApiClientError && (e.status === 409 || (newSession && e.retryable))) void refreshCatalogue();
    } finally { setBusy(false); }
  };
  const begin = (lesson: ListeningCard | ListeningLesson) => void openSession(() => startListeningSession(lesson), true);
  const openHistory = (id: string) => void openSession(() => getListeningSession(id));

  const browse = () => {
    audio.current?.pause();
    setSession(null);
    setError('');
    setAnswers({});
    setTutorial(null);
    remember(ACTIVE_KEY, null);
    void refreshCatalogue();
    window.scrollTo(0, 0);
    requestAnimationFrame(() => document.getElementById('listening-title')?.focus());
  };

  const setAnswer = (id: string, value: ListeningAnswer) => {
    if (!session) return;
    const next = { ...answers, [id]: value };
    setAnswers(next);
    setDraftWarning(!remember(draftKey(session), JSON.stringify(next)));
  };

  const submit = async () => {
    if (!session || session.status !== 'active') return;
    setBusy(true);
    setError('');
    try {
      const data = await submitListeningSession(session.session_id, answers);
      showSession(data);
      void refreshCatalogue();
    } catch (e) {
      setError(e instanceof ApiClientError ? e.message : '提交失败，请检查连接后重试。');
      if (e instanceof ApiClientError && (e.retryable || e.status === 409)) {
        try {
          const saved = await getListeningSession(session.session_id);
          if (saved.status === 'completed') { showSession(saved); setError(''); void refreshCatalogue(); }
        } catch { /* Keep the draft available for retry. */ }
      }
    } finally { setBusy(false); }
  };

  const openTutorial = (id: string | null) => {
    if (!session) return;
    audio.current?.pause();
    setTutorial(id);
    remember(tutorialKey(session.session_id), id);
    if (id === null && tutorial) requestAnimationFrame(() => document.getElementById('listening-revisit-' + tutorial)?.focus());
  };

  const playEvidence = async (start: number, end: number) => {
    const player = audio.current;
    if (!player) return;
    try {
      clipEnd.current = end;
      player.currentTime = start;
      await player.play();
    } catch {
      clipEnd.current = null;
      setAudioError('音频暂时无法播放，请确认音频已加载后重试。');
    }
  };

  const completed = session?.status === 'completed';
  const allAnswered = !!session && session.lesson.questions.every(q => isListeningAnswer(q, answers[q.id], true));
  const catalogueData = 'data' in catalogue ? catalogue.data : undefined;
  return <main className="learn-page listening-page">
    <button className="focus-button-quiet learn-back-link" type="button" onClick={() => onNavigate('home')}>← 返回 Learn</button>
    <header className="focus-page-header">
      <h1 className="focus-page-title" id="listening-title" data-workspace-heading tabIndex={-1}>Listening · 听力</h1>
      <p className="focus-page-subtitle">选一套材料完成练习，提交后回听证据并复盘错题。</p>
    </header>
    {error && <p role="alert" className="wb-alert danger">{error}</p>}
    {!session && <>
      {busy && <p role="status">正在打开听力练习…</p>}
      {catalogue.status === 'error' && <p className="focus-notice danger" role="alert">
        无法读取听力材料或练习进度。<button type="button" className="focus-button-quiet" onClick={() => void refreshCatalogue()}>重新加载</button>
      </p>}
      {catalogueData ? <ListeningCatalogue cards={catalogueData[0]} history={catalogueData[1]}
        busy={busy || catalogue.status !== 'success'} onStart={begin} onOpen={openHistory} />
        : catalogue.status !== 'error' && <p role="status">正在读取听力材料…</p>}
    </>}
    {session && <>
      <button type="button" className="focus-button-quiet listening-back" disabled={busy} onClick={browse}>← 返回材料列表</button>
      <section className="focus-card focus-card-quiet listening-audio" aria-label="听力音频播放器">
        <div>
          <p className="listening-material-meta">{categories[session.lesson.category]} · {lessonTime(session.lesson.duration_seconds)} · {session.lesson.questions.length} 题</p>
          <h2 id="listening-practice-title" tabIndex={-1} lang="en">{session.lesson.title}</h2>
          <p lang="en">{session.lesson.scenario}</p>
        </div>
        <audio key={session.session_id} ref={audio} controls preload="metadata" src={session.lesson.audio_url} aria-label="英语听力音频"
          onPlay={pauseOtherListeningClips} onCanPlay={() => setAudioError('')}
          onTimeUpdate={event => {
            const player = event.currentTarget;
            if (clipEnd.current !== null && player.currentTime >= clipEnd.current) {
              player.pause();
              clipEnd.current = null;
            }
          }}
          onError={() => setAudioError('音频文件无法加载。请重试；如果问题持续，请返回后再进入练习。')} />
        <details className="listening-audio-note">
          <summary>音频来源、授权和版本</summary>
          <p lang="en">{session.lesson.audio_source} {session.lesson.rights}</p>
          <p>{session.lesson.audio_version} · {session.lesson.content_version}</p>
        </details>
        {audioError && <p role="alert" className="wb-alert danger">{audioError}</p>}
      </section>
      <section className="listening-questions" aria-label="听力题目">{session.lesson.questions.map((q, index) => {
        const result = session.results?.[index];
        return <Fragment key={q.id}>
          <fieldset className="focus-card focus-card-quiet listening-question">
            <legend lang="en">{q.number}. {q.prompt}</legend>
            <ListeningAnswerField question={q} answer={answers[q.id]} disabled={session.status !== 'active' || busy}
              onAnswer={value => setAnswer(q.id, value)} />
            {result && <div className="listening-result">
              <strong>{result.is_correct ? '回答正确' : '你的答案：' + formatListeningAnswer(result.submitted_answer)}</strong>
              <p>答案：<span lang="en">{formatListeningAnswer(q.correct_answer)}。{q.explanation}</span></p>
              {q.start_seconds !== undefined && q.end_seconds !== undefined &&
                <button type="button" className="focus-button-quiet"
                  onClick={() => void playEvidence(q.start_seconds!, q.end_seconds!)}>
                  ↗ 听取 {q.start_seconds}–{q.end_seconds} 秒片段
                </button>}
              {result.tutorial_available && <button type="button" id={'listening-revisit-' + q.id} className="wb-btn"
                disabled={busy} aria-expanded={tutorial === q.id} onClick={() => openTutorial(tutorial === q.id ? null : q.id)}>
                {tutorial === q.id ? '收起错题教学' : '进入错题教学'}
              </button>}
              {result.tutorial_unavailable_reason && <p>{tutorialUnavailable[result.tutorial_unavailable_reason]}</p>}
            </div>}
          </fieldset>
          {result?.tutorial_available && tutorial === q.id &&
            <ListeningTutorialPanel key={session.session_id + ':' + q.id}
              sessionId={session.session_id} questionId={q.id} onClose={() => openTutorial(null)} />}
        </Fragment>;
      })}</section>
      {!completed ? <div className="listening-submit">
        <p aria-live="polite">{draftWarning ? '无法保存本地草稿，请在离开前提交作答。' : '作答草稿会保存在这台设备的当前档案中。'}</p>
        <button className="wb-btn primary" type="button" disabled={busy || !allAnswered || session.status !== 'active'}
          onClick={() => void submit()}>{busy ? '正在评分…' : '提交并查看结果'}</button>
      </div> : <section className="focus-card focus-card-quiet listening-score">
        <h2>本次结果：{session.score} / {session.lesson.questions.length}</h2><p>{session.assessment_note}</p>
        <p>评价来源：服务端规则校验 · {session.lesson.evaluation_rule_version}</p>
        <button type="button" className="wb-btn primary" disabled={busy} onClick={() => begin(session.lesson)}>再做一次</button>
      </section>}
    </>}
  </main>;
}
