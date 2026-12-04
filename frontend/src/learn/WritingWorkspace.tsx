import { useCallback, useEffect, useMemo, useRef, useState, type MutableRefObject } from 'react';
import { ApiClientError } from '../api/client';
import {
  getWritingRevision, getWritingSession, listWritingTasks, openWriting, saveWritingDraft, submitWriting,
  type WritingRevision, type WritingSession, type WritingSubmission, type WritingTaskCard,
} from '../api/writing';
import type { WorkspaceId } from '../app-shell/navigation';
import { useApiResource } from '../learning-workspace/useApiResource';
import { compareWriting, countWritingWords } from './writingText';
import {
  clearOwnWritingDraft, clearWritingIntent, hasWritingIntent, inspectWritingRecovery, ownDraftKey,
  preferServerDraft, readWritingDraft, rememberWritingDraft, rememberWritingIntent, restoreWritingDraft,
  type DraftCopy,
} from './writingRecovery';
import './writing.css';

type Navigate = (workspace: WorkspaceId) => void;
type WritingNavigationProps = { onNavigate: Navigate; navigationGuard: MutableRefObject<(() => boolean) | null> };

const formatDate = (value: string) => new Date(value).toLocaleString();
const isConflict = (error: unknown) => error instanceof ApiClientError && error.status === 409;
const selectedTaskKey = 'verbatrail.writing.selected-task';
const questionTypes: Record<WritingTaskCard['question_type'], string> = {
  discussion: '双边讨论', opinion: '观点论述', advantages_disadvantages: '利弊分析',
  problem_solution: '问题与解决方案', two_part: '双问题',
};
const taskProgress: Record<WritingTaskCard['status'], string> = {
  not_started: '未开始', draft: '草稿中', submitted: '已有正式提交',
};

export function WritingWorkspace({ onNavigate, navigationGuard }: WritingNavigationProps) {
  const [taskId, setTaskId] = useState<string | null>(() => {
    try { return sessionStorage.getItem(selectedTaskKey); } catch { return null; }
  });

  function selectTask(next: string | null) {
    if (navigationGuard.current?.() === false) return;
    try {
      if (next) sessionStorage.setItem(selectedTaskKey, next);
      else sessionStorage.removeItem(selectedTaskKey);
    } catch { /* The catalogue remains available when the tab cannot remember its selection. */ }
    setTaskId(next);
    window.scrollTo({ top: 0, behavior: 'instant' });
  }

  return <div className="learn-page writing-page">
    {taskId
      ? <WritingTaskWorkspace key={taskId} taskId={taskId} onBrowse={() => selectTask(null)}
          onNavigate={onNavigate} navigationGuard={navigationGuard} />
      : <WritingCatalogue onNavigate={onNavigate} onSelect={selectTask} />}
  </div>;
}

function WritingCatalogue({ onNavigate, onSelect }: { onNavigate: Navigate; onSelect: (id: string) => void }) {
  const { state, retry } = useApiResource(listWritingTasks);
  return <>
    <WritingHeader onNavigate={onNavigate} />
    <section aria-labelledby="writing-catalogue-title">
      <h2 id="writing-catalogue-title">自由写作练习</h2>
      <p>选择一道 VerbaTrail 原创 Task 2 题目。</p>
      {state.status === 'success' ? <ul className="writing-catalogue">
        {state.data.map(task => <li key={task.task_id} className="focus-card focus-card-quiet">
          <article aria-labelledby={`writing-card-${task.task_id}`}>
            <p className="writing-task-meta">{task.theme} · {questionTypes[task.question_type]}</p>
            <h3 id={`writing-card-${task.task_id}`} lang="en">{task.title}</h3>
            <div className="writing-toolbar">
              <span>{taskProgress[task.status]}</span>
              <button className="focus-button-secondary" type="button" onClick={() => onSelect(task.task_id)}>
                {task.status === 'not_started' ? '开始写作' : '继续写作'}
              </button>
            </div>
          </article>
        </li>)}
      </ul> : state.status === 'error' ? <p className="focus-notice danger" role="alert">
        暂时无法读取题目列表。<button className="focus-button-quiet" onClick={() => void retry()}>重新加载题目</button>
      </p> : <p role="status">正在读取写作题目…</p>}
    </section>
  </>;
}

function WritingTaskWorkspace({ taskId, onBrowse, ...navigation }: WritingNavigationProps & {
  taskId: string;
  onBrowse: () => void;
}) {
  const load = useCallback((signal: AbortSignal) => openWriting(signal, taskId), [taskId]);
  const { state, retry } = useApiResource(load);
  if (state.status === 'success') {
    return <WritingEditor key={state.data.session_id} session={state.data} onBrowse={onBrowse} {...navigation} />;
  }
  return <>
    <WritingHeader onNavigate={navigation.onNavigate} />
    <button className="focus-button-quiet" onClick={onBrowse}>← 返回题目列表</button>
    {state.status === 'error' ? <p className="focus-notice danger" role="alert">
      暂时无法打开这道题。<button className="focus-button-quiet" onClick={() => void retry()}>重试打开</button>
    </p> : <p role="status">正在加载写作练习…</p>}
  </>;
}

function WritingHeader({ onNavigate, notice }: { onNavigate: Navigate; notice?: string }) {
  return <>
    <button className="focus-button-quiet learn-back-link" onClick={() => onNavigate('home')}>← 返回 Learn</button>
    <header className="focus-page-header">
      <p className="focus-eyebrow">IELTS WRITING</p>
      <h1 className="focus-page-title" data-workspace-heading tabIndex={-1}>Writing · 写作</h1>
    </header>
    <section className="focus-card writing-task" aria-labelledby="guided-writing-title">
      <h2 id="guided-writing-title">写作诊断与专项练习</h2>
      <p>选一张 Academic Task 1 图表或一道 Task 2 议论文。提交后看原文讲解、回答追问，再修订和练新题。</p>
      <button className="focus-button" onClick={() => onNavigate('writing-assessment')}>开始或继续引导写作</button>
      {notice && <p className="focus-notice warning" role="alert">{notice}</p>}
      <p>引导写作使用已有的初始评估记录。自由练习按题目保存草稿和提交历史。</p>
    </section>
  </>;
}

function WritingEditor({ session, onBrowse, onNavigate, navigationGuard }: WritingNavigationProps & {
  session: WritingSession;
  onBrowse: () => void;
}) {
  const { session_id: id, task } = session;
  const [recovery, setRecovery] = useState(() => inspectWritingRecovery(id));
  const [restored] = useState(() => restoreWritingDraft(id, session.draft, recovery.drafts));
  const [saved, setSaved] = useState(session.draft);
  const [body, setBody] = useState(restored?.body ?? saved.body);
  const [pending, setPending] = useState<WritingSubmission | null>(null);
  const [uncertain, setUncertain] = useState(restored?.uncertainVersion ?? null);
  const [conflict, setConflict] = useState(false);
  const [busy, setBusy] = useState<'save' | 'submit' | 'refresh' | null>(null);
  const [error, setError] = useState('');
  const [leaveNotice, setLeaveNotice] = useState('');
  const [cacheAvailable, setCacheAvailable] = useState(true);
  const [revisions, setRevisions] = useState(session.revisions);
  const [selected, setSelected] = useState(session.revisions[0]?.id ?? '');
  const [previous, setPrevious] = useState(session.revisions[1]?.id ?? '');
  const [texts, setTexts] = useState<Record<string, WritingRevision>>({});
  const [previewError, setPreviewError] = useState('');
  const [previewRetry, setPreviewRetry] = useState(0);
  const working = useRef<typeof busy>(null);
  const currentBody = useRef(body);
  const confirmedDraft = useRef<WritingSession['draft'] | null>(uncertain === null ? saved : null);
  const uncertainVersion = useRef(uncertain);
  const baseVersion = useRef(restored?.version ?? saved.version);
  const recoveryKey = useRef(restored?.key ?? ownDraftKey(id));
  const pendingIntent = useRef(pending);
  const words = countWritingWords(body);
  const dirty = body !== saved.body;
  const latest = revisions[0];
  const latestBody = latest ? texts[latest.id]?.body : undefined;
  const canSubmit = !!pending || (!!words && body !== latestBody && (!latest || latestBody !== undefined || dirty));

  function refreshRecovery() {
    setRecovery(inspectWritingRecovery(id));
  }

  useEffect(() => {
    const refresh = () => setRecovery(inspectWritingRecovery(id));
    window.addEventListener('storage', refresh);
    return () => window.removeEventListener('storage', refresh);
  }, [id]);

  function rememberCurrent() {
    const stored = rememberWritingDraft(id, {
      body: currentBody.current, version: baseVersion.current, uncertainVersion: uncertainVersion.current,
    });
    if (stored) recoveryKey.current = ownDraftKey(id);
    setCacheAvailable(stored);
    refreshRecovery();
    return stored;
  }

  function markUncertain(version: number | null) {
    uncertainVersion.current = version;
    setUncertain(version);
    if (version !== null) confirmedDraft.current = null;
  }

  function preferConfirmed() {
    preferServerDraft(id);
    if (clearOwnWritingDraft(id)) recoveryKey.current = ownDraftKey(id);
    refreshRecovery();
  }

  function confirmDraft(next: WritingSession['draft']) {
    markUncertain(null);
    confirmedDraft.current = next;
    setSaved(next);
  }

  function acceptDraft(next: WritingSession['draft']) {
    confirmDraft(next);
    baseVersion.current = next.version;
    setConflict(false);
    if (currentBody.current === next.body) {
      // Retain this tab's exact text even if another tab later advances the server draft.
      if (rememberCurrent()) preferServerDraft(id);
      else preferConfirmed();
    } else rememberCurrent();
  }

  function updatePending(next: WritingSubmission | null) {
    pendingIntent.current = next;
    setPending(next);
  }

  function hasRecovery() {
    const text = currentBody.current;
    const intent = pendingIntent.current;
    if (intent && !hasWritingIntent(id, intent)) return false;
    if (intent?.body === text) return true;
    const local = readWritingDraft(recoveryKey.current);
    if (confirmedDraft.current?.body === text) {
      const copies = inspectWritingRecovery(id).drafts;
      const next = restoreWritingDraft(id, confirmedDraft.current, copies);
      return !next || next.body === text;
    }
    return local?.body === text && local.version === baseVersion.current && local.uncertainVersion === uncertainVersion.current;
  }

  useEffect(() => {
    navigationGuard.current = () => {
      if (!working.current && hasRecovery()) return true;
      setLeaveNotice(working.current
        ? '正在保存或确认写作记录。请等待处理结束后再切换。'
        : '当前正文或待确认的提交尚未可靠保存。已留在编辑器中，请重试保存或提交后再切换。');
      return false;
    };
    const protect = (event: BeforeUnloadEvent) => {
      if (!working.current && hasRecovery()) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', protect);
    return () => {
      navigationGuard.current = null;
      window.removeEventListener('beforeunload', protect);
    };
  }, [id, navigationGuard]);

  async function writeDraft(version: number) {
    const text = currentBody.current;
    markUncertain(version);
    rememberCurrent();
    try {
      acceptDraft(await saveWritingDraft(id, { body: text, version }));
    } catch (failure) {
      if (isConflict(failure)) {
        markUncertain(null);
        setConflict(true);
      }
      else setError('草稿未同步到服务器。结果尚未确认，请重新核对后再保存。');
      rememberCurrent();
    }
  }

  async function save() {
    const unknown = uncertainVersion.current;
    if (working.current || (conflict && unknown === null) || pendingIntent.current || (!dirty && unknown === null)) return;
    working.current = unknown === null ? 'save' : 'refresh';
    setBusy(working.current);
    setError('');
    try {
      if (unknown === null) {
        await writeDraft(baseVersion.current);
        return;
      }
      const view = await getWritingSession(id);
      const observed = view.draft;
      if (observed.version < unknown) throw new Error('Draft version moved backward.');
      // A read at the old version could precede the lost write. Advance it
      // conditionally using the observed text before relying on that snapshot.
      const checked = observed.version === unknown ? await saveWritingDraft(id, {
        body: observed.body, version: observed.version, advance_version: true,
      }) : observed;
      if (checked.version <= unknown) throw new Error('Draft version was not retired.');
      if (checked.body === currentBody.current) {
        acceptDraft(checked);
      } else if (observed.version === unknown && baseVersion.current === unknown) {
        confirmDraft(checked);
        baseVersion.current = checked.version;
        await writeDraft(checked.version);
      } else {
        confirmDraft(checked);
        setConflict(true);
        rememberCurrent();
      }
    } catch {
      setError('草稿写入结果仍不确定。当前文字已保留，请重试核对服务器草稿。');
    } finally {
      working.current = null;
      setBusy(null);
    }
  }

  useEffect(() => {
    if (!dirty || busy || error || pending || conflict || uncertain !== null) return;
    const timer = window.setTimeout(() => void save(), 650);
    return () => window.clearTimeout(timer);
  }, [body, saved, busy, error, pending, conflict, uncertain]);

  useEffect(() => {
    const missing = [...new Set([selected, previous, latest?.id ?? ''])]
      .filter(revision => revision && !texts[revision]);
    if (!missing.length) return;
    let active = true;
    setPreviewError('');
    Promise.all(missing.map(revision => getWritingRevision(id, revision))).then(loaded => {
      if (active) setTexts(values => ({ ...values, ...Object.fromEntries(loaded.map(item => [item.id, item])) }));
    }).catch(() => {
      if (active) setPreviewError('暂时无法读取历史正文。');
    });
    return () => { active = false; };
  }, [id, selected, previous, latest?.id, texts, previewRetry]);

  async function sendSubmission(intent: WritingSubmission) {
    if (working.current) return;
    if (!rememberWritingIntent(id, intent)) {
      setError('无法读回这次提交的恢复记录。正文仍保留，恢复存储后可用同一编号重试。');
      return;
    }
    refreshRecovery();
    working.current = 'submit';
    setBusy('submit');
    setError('');
    // A formal submit also updates the mutable draft before storing the revision.
    markUncertain(Math.max(uncertainVersion.current ?? 0, intent.version));
    rememberCurrent();
    try {
      const result = await submitWriting(id, intent);
      setTexts(values => ({ ...values, [result.id]: result }));
      setSelected(result.id);
      setPrevious(result.source_revision_id ?? '');
      const cleared = clearWritingIntent(id, intent);
      if (pendingIntent.current?.idempotency_key === intent.idempotency_key) updatePending(null);
      refreshRecovery();
      try {
        const updated = await getWritingSession(id);
        setRevisions(updated.revisions);
        const checked = updated.draft;
        if (checked.version <= intent.version || checked.version <= (uncertainVersion.current ?? -1)) {
          throw new Error('The draft version is not confirmed.');
        }
        if (checked.body === currentBody.current || checked.version === baseVersion.current) {
          acceptDraft(checked);
        } else {
          confirmDraft(checked);
          setConflict(true);
          rememberCurrent();
        }
        if (!cleared) setError('正式提交已确认，但本地意图无法清理。重试仍沿用原编号。');
      } catch {
        setError('正式提交已确认。草稿版本暂未核对，请重试保存草稿以同步。');
      }
    } catch (failure) {
      if (isConflict(failure)) {
        setError('原提交遇到版本冲突。正文和编号仍然保留，可重试原请求，或明确结束该提交后核对草稿。');
      } else if (failure instanceof ApiClientError && failure.status === 422) {
        setError('服务器无法接受这次提交。可明确结束该提交，再修改正文。');
      } else {
        setError('暂时无法确认提交结果。原文仍保留，重试将使用同一个提交编号。');
      }
    } finally {
      working.current = null;
      setBusy(null);
    }
  }

  function submit() {
    if (working.current) return;
    if (pendingIntent.current) { void sendSubmission(pendingIntent.current); return; }
    if (conflict || uncertainVersion.current !== null || !canSubmit) return;
    const intent = { body: currentBody.current, version: baseVersion.current, idempotency_key: crypto.randomUUID() };
    updatePending(intent);
    void sendSubmission(intent);
  }

  function discardSubmission(intent: WritingSubmission) {
    if (working.current || !window.confirm('结束这次待确认提交？此操作不会撤销服务端可能已经登记的正式记录。')) return;
    if (!clearWritingIntent(id, intent)) {
      setError('无法清理这次提交的恢复记录，请在本地存储可用时重试。');
      return;
    }
    if (pendingIntent.current?.idempotency_key === intent.idempotency_key) updatePending(null);
    setError('');
    refreshRecovery();
  }

  async function resolveConflict(useLocal: boolean) {
    if (working.current || pendingIntent.current || uncertainVersion.current !== null) return;
    working.current = 'refresh';
    setBusy('refresh');
    try {
      const updated = await getWritingSession(id);
      setRevisions(updated.revisions);
      if (useLocal && currentBody.current !== updated.draft.body) {
        // The user explicitly chose local text over the latest server draft.
        baseVersion.current = updated.draft.version;
        setConflict(false);
        await writeDraft(updated.draft.version);
      } else {
        currentBody.current = updated.draft.body;
        setBody(updated.draft.body);
        acceptDraft(updated.draft);
      }
    } catch {
      setError('无法同步最新草稿，本地编辑内容仍保留。');
    } finally {
      working.current = null;
      setBusy(null);
    }
  }

  function useRecoveryCopy(copy: DraftCopy) {
    if (working.current || pendingIntent.current) return;
    // Keep the current text recoverable before switching to a different copy.
    if (confirmedDraft.current?.body !== currentBody.current || !hasRecovery()) {
      setError('请先保存当前正文，再切换到另一份恢复草稿。');
      return;
    }
    const version = Math.max(uncertainVersion.current ?? -1, copy.uncertainVersion ?? -1);
    markUncertain(version < 0 ? null : version);
    baseVersion.current = copy.version;
    recoveryKey.current = copy.key;
    currentBody.current = copy.body;
    setBody(copy.body);
    setConflict(version < 0 && (copy.version !== saved.version || !confirmedDraft.current) && copy.body !== saved.body);
    setError('');
    // Keep the old copy under its own key when opening it in another tab.
    rememberCurrent();
  }

  const chosen = revisions.find(item => item.id === selected);
  const earlier = revisions.find(item => item.id === previous);
  const chosenText = texts[selected]?.body;
  const earlierText = texts[previous]?.body;
  const changes = useMemo(() => earlierText !== undefined && chosenText !== undefined
    ? compareWriting(earlierText, chosenText) : null, [earlierText, chosenText]);
  const otherDrafts = recovery.drafts.filter(copy => copy.body !== body && copy.body !== saved.body);
  const canCleanDraft = confirmedDraft.current?.body === body && otherDrafts.some(copy => copy.key === ownDraftKey(id));

  return <>
    <WritingHeader onNavigate={onNavigate} notice={leaveNotice} />
    <button className="focus-button-quiet" onClick={onBrowse}>← 返回题目列表</button>
    <section className="focus-card focus-card-quiet writing-task" aria-labelledby="writing-task-title">
      <h2 id="writing-task-title" lang="en">{task.title}</h2>
      <p lang="en">{task.prompt}</p>
      <p lang="en">{task.instruction}</p>
      <p>请用英语作答。建议至少 {task.suggested_words} 词。</p>
      <details className="focus-disclosure">
        <summary>本题写作自查</summary>
        <ul>{task.checklist.map(item => <li key={item}>{item}</li>)}</ul>
      </details>
    </section>
    <form className="focus-card writing-editor" onSubmit={event => { event.preventDefault(); void submit(); }}>
      <div className="writing-toolbar">
        <label htmlFor="writing-essay">作文草稿</label>
        <span id="writing-word-count">{words} 词 · 建议至少 {task.suggested_words} 词</span>
      </div>
      <textarea id="writing-essay" className="focus-textarea" lang="en" spellCheck
        value={body} maxLength={task.max_characters} readOnly={!!pending || busy === 'refresh'}
        aria-describedby="writing-word-count writing-save-status"
        onChange={event => {
          if (pendingIntent.current || working.current === 'refresh' || working.current === 'submit') return;
          const text = event.target.value;
          currentBody.current = text;
          setBody(text);
          if (!conflict) setError('');
          rememberCurrent();
        }} />
      <div className="writing-toolbar">
        <span id="writing-save-status" role="status">
          {busy === 'save' ? '正在保存草稿…' : pending ? '提交结果待确认'
            : uncertain !== null ? '服务器草稿版本待核对'
              : dirty || conflict ? '有未同步的修改'
              : `服务器草稿已保存 · ${formatDate(saved.updated_at)}`}
        </span>
        <div className="focus-actions">
          <button className="focus-button-secondary" type="button" disabled={!!busy || !!pending || (conflict && uncertain === null) || (!dirty && uncertain === null)}
            onClick={() => void save()}>保存草稿</button>
          <button className="focus-button" type="submit"
            disabled={!!busy || (!pending && (conflict || uncertain !== null || !canSubmit))}>
            {busy === 'submit' ? '正在提交…' : pending ? '重试提交' : latest ? '提交修订版' : '提交作文'}
          </button>
        </div>
      </div>
      {!cacheAvailable && <p role="alert">浏览器无法保存本地副本。请在离开前确认草稿已同步到服务器。</p>}
      {error && <p className="focus-notice danger" role="alert">{error}</p>}
      {conflict && uncertain === null && <div className="focus-notice warning">
        <p role="alert">服务器已有另一份草稿。请选择保留当前编辑，或用服务器文本替换编辑器中的草稿。</p>
        <div className="focus-actions">
          <button className="focus-button-secondary" type="button" disabled={!!busy}
            onClick={() => void resolveConflict(true)}>用当前文本覆盖服务器草稿</button>
          <button className="focus-button-secondary" type="button" disabled={!!busy}
            onClick={() => void resolveConflict(false)}>使用服务器草稿</button>
        </div>
      </div>}
    </form>
    {(!recovery.available || pending || recovery.intents.length > 0 || otherDrafts.length > 0) &&
      <section className="focus-card" aria-labelledby="writing-recovery-title">
        <h2 id="writing-recovery-title">写作恢复记录</h2>
        {!recovery.available && <p role="alert">暂时无法读取所有本地恢复记录。请恢复存储访问后重新读取。</p>}
        <button type="button" className="focus-button-quiet" onClick={refreshRecovery}>重新读取恢复记录</button>
        {canCleanDraft &&
          <button type="button" className="focus-button-secondary" disabled={!!busy} onClick={() => {
            preferConfirmed();
            setLeaveNotice('');
          }}>重新核对已保存草稿</button>}
        {[...recovery.intents.filter(intent => intent.idempotency_key !== pending?.idempotency_key), ...(pending ? [pending] : [])]
          .map(intent => <details key={intent.idempotency_key} data-writing-intent={intent.idempotency_key}>
            <summary>待确认提交 · 草稿版本 {intent.version} · {intent.idempotency_key}</summary>
            <pre className="assessment-writing-submitted-body" lang="en">{intent.body}</pre>
            {intent.idempotency_key !== pending?.idempotency_key &&
              <button type="button" className="focus-button-secondary" disabled={!!busy || !!pending}
                onClick={() => void sendSubmission(intent)}>重试此提交</button>}
            <button type="button" className="focus-button-quiet" disabled={!!busy}
              onClick={() => discardSubmission(intent)}>结束此待确认提交</button>
          </details>)}
        {otherDrafts.map(copy =>
          <details key={copy.key}>
            <summary>本地草稿 · 版本 {copy.version}</summary>
            <pre className="assessment-writing-submitted-body" lang="en">{copy.body}</pre>
            <button type="button" className="focus-button-secondary" disabled={!!busy || !!pending}
              onClick={() => useRecoveryCopy(copy)}>恢复这份草稿</button>
          </details>)}
      </section>}
    <section className="focus-card focus-card-quiet writing-history" aria-labelledby="writing-history-title">
      <div className="writing-toolbar">
        <h2 id="writing-history-title">提交历史与反馈</h2>
        <button className="focus-button-quiet" onClick={() => onNavigate('profile')}>查看学习档案 →</button>
      </div>
      {chosen ? <>
        <div className="writing-selects">
          <label>查看版本
            <select value={selected} onChange={event => {
              const revision = revisions.find(item => item.id === event.target.value)!;
              setSelected(revision.id);
              setPrevious(revision.source_revision_id ?? '');
            }}>
              {revisions.map(item => <option key={item.id} value={item.id}>第 {item.number} 版 · {formatDate(item.submitted_at)}</option>)}
            </select>
          </label>
          <label>与早期版本比较
            <select value={previous} onChange={event => setPrevious(event.target.value)}>
              <option value="">只查看正文</option>
              {revisions.filter(item => item.number < chosen.number).map(item =>
                <option key={item.id} value={item.id}>第 {item.number} 版</option>)}
            </select>
          </label>
        </div>
        <h3>自动文本检测</h3>
        <p>{chosen.feedback.word_count} 词 · {chosen.feedback.paragraph_blocks} 个由空行分隔的文本段落。
          {chosen.feedback.below_suggested_words ? ` 低于建议的 ${task.suggested_words} 词。` : ' 达到建议字数。'}
        </p>
        {earlier && <p>相比第 {earlier.number} 版，字数变化：{chosen.feedback.word_count - earlier.feedback.word_count} 词。</p>}
        {previewError && <p role="alert">{previewError} <button className="focus-button-quiet" onClick={() => setPreviewRetry(n => n + 1)}>重试读取</button></p>}
        {!previewError && (chosenText === undefined || (earlier && earlierText === undefined)) && <p role="status">正在加载正文…</p>}
        {changes ? <div className="writing-diff">
          <p>按行比较：+ 新增，− 删除，空白标记表示相同。</p>
          <pre aria-label="正文变化" lang="en">{changes.map((line, index) =>
            <span key={index} className={`writing-line ${line.kind}`}>{line.kind === 'same' ? '  ' : line.kind === 'added' ? '+ ' : '− '}{line.text}{'\n'}</span>)}</pre>
        </div> : chosenText !== undefined && <div className="writing-diff">
          {earlierText !== undefined && <><p>行数较多，以下并列显示两版正文。</p><pre aria-label="较早正文" lang="en">{earlierText}</pre></>}
          <pre aria-label="提交正文" lang="en">{chosenText}</pre>
        </div>}
      </> : <p>提交后可以查看文本检测结果和每一版的正文。</p>}
      <p><strong>尚未评估：</strong>论证、内容质量、词汇、语法准确性和 IELTS Band。</p>
    </section>
  </>;
}
