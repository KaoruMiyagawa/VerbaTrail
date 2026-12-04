import { useEffect, useRef, useState } from 'react';
import type { WorkspaceId } from '../app-shell/navigation';
import { MobileDisclosure } from '../app-shell/MobileDisclosure';
import { decideStudy, skipStudy, startStudy, studyHistory, syncStudy, type StudyCandidate, type StudyPlan } from '../api/studyAgent';
import { localTransferSignals } from '../review-workspace/IndependentReview';
import { ACTIVE_DAILY, ACTIVE_STUDY, OPEN_STUDY, STUDY_LEARNER, openStudyTask, studySpeakingState } from './studyHandoff';
import { coachExample, coachInstruction } from './ieltsTutor';

const labels = { reading: '阅读', listening: '听力', writing: '写作', speaking: '口语' };
const actionNames = { collect_evidence: '收集证据', diagnose: '诊断', practice: '专项训练', transfer: '独立迁移', review: '延迟复习' };
const lessonActions: Record<StudyCandidate['action'], string> = {
  collect_evidence: '开始练习', diagnose: '打开证据追问', practice: '开始专项训练',
  transfer: '开始独立新题', review: '开始延迟复习',
};
const chartInstructions: Record<StudyCandidate['action'], string> = {
  collect_evidence: '先概括图表的主要变化，再选有代表性的数值作比较。',
  diagnose: '对照原文和图表，检查数字、年份与变化方向各自对应什么。',
  practice: '在同一张图上修订原来的比较。用图表数据说明变化。',
  transfer: '独立描述新图。提交后再核对同类比较有没有写准。',
  review: '独立完成图表比较，再核对对应数据。',
};
const fallbacks: Record<string, string> = {
  not_requested: '本次使用本地规则', model_unavailable: '模型当前不可用', budget_exhausted: '今日模型预算已用完',
  budget_overrun: '模型调用超出本次预算', candidate_rejected: '模型选择超出授权候选范围',
  invalid_decision: '结构化模型输出无法验证', interrupted: '模型调用中断', no_candidate: '没有符合条件的候选任务',
  MODEL_TIMEOUT: '模型响应超时', MODEL_RATE_LIMITED: '模型调用受限', MODEL_AUTH_ERROR: '模型连接认证失败',
  MODEL_SERVICE_UNAVAILABLE: '模型当前不可用', MODEL_INVALID_JSON: '模型返回的结构无法读取',
  MODEL_SCHEMA_VALIDATION_ERROR: '模型返回的决策未通过校验',
};
const localState = () => studySpeakingState().catch(() => []);
const isActive = (plan: StudyPlan) => ['recommended', 'planning', 'starting', 'running'].includes(plan.state);

async function nextPlan(minutes: number, allow: boolean) {
  const [speaking, review] = await Promise.all([localState(), localTransferSignals(STUDY_LEARNER).catch(() => [])]);
  return decideStudy(STUDY_LEARNER, {
    request_key: crypto.randomUUID(), minutes, allow_model: allow, speaking, review_signals: review.slice(0, 250),
  });
}

function TaskCard({ candidate, guided = false }: { candidate: StudyCandidate; guided?: boolean }) {
  const chart = candidate.source?.format === 'academic_chart';
  const example = guided && !chart ? coachExample(candidate.skill, candidate.action) : undefined;
  return <>
    <p className="focus-review-meta">{labels[candidate.skill]} · {actionNames[candidate.action]} · 约 {candidate.minutes} 分钟</p>
    <h3>{candidate.title}</h3>
    <p>{candidate.reason}</p>
    {guided && candidate.goal_reason && <p>{candidate.goal_reason}</p>}
    {candidate.target && <p>关注 {candidate.target}</p>}
    {guided && <div className="tutor-instruction">
      <h4>这节课怎么练</h4><p>{chart ? chartInstructions[candidate.action] : coachInstruction(candidate.skill, candidate.action)}</p>
      {example && <details className="focus-disclosure"><summary>看一个同类示范</summary>
        <p lang="en">{example.text}</p><p>{example.explanation}</p>
      </details>}
    </div>}
    {candidate.evidence.length > 0 && <details className="focus-disclosure"><summary>查看关联证据</summary>
      <ul>{candidate.evidence.map(id => <li key={id} title={id}>
        {candidate.evidence_notes[id] ?? '原学习记录可在学习档案中追溯。'}
      </li>)}</ul></details>}
  </>;
}

function LessonFeedback({ lesson }: { lesson: StudyPlan }) {
  const result = lesson.result;
  if (!result) return null;
  const candidate = lesson.candidates.find(item => item.id === (lesson.action_id ?? lesson.selected_id));
  return <section className="agent-lesson-feedback" aria-labelledby="agent-feedback-heading">
    <div className="agent-feedback-header">
      <h2 id="agent-feedback-heading">上节课讲解</h2>
      {candidate && <span>{labels[candidate.skill]} · {actionNames[candidate.action]}</span>}
    </div>
    <p>{result.teaching?.observation ?? result.summary}</p>
    {result.teaching?.quote && <blockquote lang="en">{result.teaching.quote}</blockquote>}
    {result.teaching?.explanation && <p className="agent-feedback-explanation">{result.teaching.explanation}</p>}
  </section>;
}

export function AdaptiveStudyPanel({ onNavigate, dedicated = false, goalRevision = 0 }: {
  onNavigate: (workspace: WorkspaceId) => void;
  dedicated?: boolean;
  goalRevision?: number;
}) {
  const [open, setOpen] = useState(() => dedicated || sessionStorage.getItem(OPEN_STUDY) === 'open');
  const [minutes, setMinutes] = useState(15);
  const [allow, setAllow] = useState(false);
  const [plan, setPlan] = useState<StudyPlan | null>(null);
  const [history, setHistory] = useState<StudyPlan[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inFlight = useRef(false);

  async function run(action: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true); setError('');
    try { await action(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : '无法读取学习决策。'); }
    finally { setBusy(false); inFlight.current = false; }
  }

  async function load() {
    let rows = await studyHistory(STUDY_LEARNER);
    let current = rows.find(isActive);
    if (current?.state === 'running') {
      const synced = await syncStudy(STUDY_LEARNER, current.id, await localState());
      rows = rows.map(row => row.id === synced.id ? synced : row);
      current = synced;
    }
    setHistory(rows);
    const saved = current ?? rows[0];
    setMinutes(saved?.minutes ?? 15);
    setAllow(saved?.allow_model ?? false);
    setPlan(current && (current.state === 'running' || current.state === 'starting')
      ? current : await nextPlan(saved?.minutes ?? 15, saved?.allow_model ?? false));
  }
  useEffect(() => { if (open) void run(load); }, [open, goalRevision]);

  async function enter(candidateId: string) {
    if (!plan) return;
    const item = plan.state === 'running' ? plan : await startStudy(STUDY_LEARNER, plan.id, candidateId, await localState());
    setPlan(item);
    if (item.state === 'running') onNavigate(await openStudyTask(item));
    if (item.state === 'blocked') setError(item.result?.summary ?? '任务当前不可用。');
  }

  const current = plan?.candidates.find(candidate => candidate.id === (plan.action_id ?? plan.selected_id));
  const recentFeedback = dedicated && plan?.state !== 'running' && history.find(row => row.state === 'completed' && row.result);
  const preferences = <div className="focus-actions agent-preferences">
    <label>可用分钟 <input type="number" min={1} max={120} value={minutes}
      disabled={busy} onChange={event => setMinutes(Number(event.target.value))} /></label>
    <label><input type="checkbox" checked={allow} disabled={busy} onChange={event => setAllow(event.target.checked)} /> 允许模型比较候选任务</label>
    <button className="focus-button-secondary" disabled={busy || !Number.isInteger(minutes) || minutes < 1 || minutes > 120}
      onClick={() => void run(async () => { setPlan(await nextPlan(minutes, allow)); setHistory(await studyHistory(STUDY_LEARNER)); })}>
      更新推荐
    </button>
  </div>;
  return <>
    {recentFeedback && <LessonFeedback lesson={recentFeedback} />}
    <section className="focus-card focus-card-quiet adaptive-study-panel" aria-labelledby="adaptive-study-title">
    <h2 id="adaptive-study-title">{dedicated ? plan?.state === 'running' ? '继续这节课' : '接下来练什么' : '智能学习'}</h2>
    {!open ? <button className="focus-button" onClick={() => {
      sessionStorage.setItem(OPEN_STUDY, 'open'); setOpen(true);
    }}>{dedicated ? '生成我的下一课' : '打开智能学习'}</button> : <>
      {!dedicated && preferences}
      {busy && <p role="status">正在读取证据或打开任务…</p>}
      {error && <p role="alert">{error} <button type="button" className="focus-button-quiet" onClick={() => void run(load)}>重新读取</button></p>}
      {!dedicated && plan && <p className="focus-help">{plan.mode === 'model' ? '模型决策' :
        '规则决策 · ' + (fallbacks[plan.model_audit.fallback ?? ''] ?? '已根据现有证据选择')}
        {!!plan.charged_tokens && ' · 本次记账 ' + plan.charged_tokens + ' tokens'}
        {!!plan.model_audit.daily_limit && ' · 每日预算 ' + plan.model_audit.daily_limit + ' tokens'}</p>}
      {current ? <>
        <div className="agent-current-task"><TaskCard candidate={current} guided={dedicated} /></div>
        <div className="focus-actions agent-task-actions">
          <button className="focus-button" disabled={busy || !plan || !['recommended', 'running', 'starting'].includes(plan.state)}
            onClick={() => void run(() => enter(current.id))}>
            {plan?.state === 'running' ? '继续这节课' : dedicated ? lessonActions[current.action] : '开始学习'}
          </button>
          <button className="focus-button-quiet" disabled={busy || !plan || !['recommended', 'running'].includes(plan.state)}
            onClick={() => void run(async () => {
              if (!plan) return;
              await skipStudy(STUDY_LEARNER, plan.id);
              localStorage.removeItem(ACTIVE_STUDY);
              setPlan(await nextPlan(minutes, allow));
              setHistory(await studyHistory(STUDY_LEARNER));
            })}>暂时跳过</button>
        </div>
        {plan?.state === 'recommended' && plan.candidates.length > 1 && <details className="focus-disclosure">
          <summary>切换任务</summary>
          {plan.candidates.filter(candidate => candidate.id !== current.id).map(candidate => <article key={candidate.id} className="focus-card">
            <TaskCard candidate={candidate} />
            <button className="focus-button-secondary" disabled={busy} onClick={() => void run(() => enter(candidate.id))}>
              选择此任务
            </button>
          </article>)}
        </details>}
      </> : plan && <p>{plan.reason}</p>}
      {history.some(row => row.result) && <details className="focus-disclosure"><summary>决策与结果记录</summary>
        <ul>{history.filter(row => row.result).map(row => <li key={row.id}>
          {row.candidates.find(item => item.id === (row.action_id ?? row.selected_id))?.title} · {row.result?.summary}
        </li>)}</ul></details>}
      {dedicated && <MobileDisclosure label="学习时间与决策方式">
        {preferences}
        {plan && <p className="focus-help">{plan.mode === 'model'
          ? `模型辅助选题 · 本次记账 ${plan.charged_tokens} tokens`
          : `本地规则选题 · ${fallbacks[plan.model_audit.fallback ?? ''] ?? '使用有效学习证据'}`}</p>}
      </MobileDisclosure>}
    </>}
    </section>
  </>;
}

export function AdaptiveStudyJourney({ workspace, onNavigate }: {
  workspace: WorkspaceId; onNavigate: (workspace: WorkspaceId) => void;
}) {
  const [result, setResult] = useState<StudyPlan | null>(null);
  const id = workspace === 'home' || workspace === 'agent-study' || localStorage.getItem(ACTIVE_DAILY) ? null : localStorage.getItem(ACTIVE_STUDY);
  useEffect(() => {
    setResult(null);
    if (!id) return;
    let active = true, checking = false;
    async function check() {
      if (!active || checking || !id || document.visibilityState === 'hidden') return;
      checking = true;
      try {
        const plan = await syncStudy(STUDY_LEARNER, id, await localState());
        if (!active || (plan.execution && plan.execution.workspace !== workspace)) return;
        if (plan.state === 'completed' || plan.state === 'blocked') {
          setResult(plan);
          window.clearInterval(timer);
        }
      } catch { /* The active task remains recoverable through the home panel. */ }
      finally { checking = false; }
    }
    const timer = window.setInterval(() => void check(), 3000);
    void check();
    return () => { active = false; window.clearInterval(timer); };
  }, [id, workspace]);
  if (!id || !result || result.id !== id || (result.execution && result.execution.workspace !== workspace)) return null;
  return <div className="agent-lesson-return">
    <span role="status">{result.state === 'completed' ? '本节练习已完成' : result.result?.summary}</span>
    <button type="button" className="focus-button-secondary" onClick={() => {
      sessionStorage.setItem(OPEN_STUDY, 'open'); onNavigate('agent-study');
    }}>{result.state === 'completed' ? '听老师讲解' : '返回 Agent 学习'}</button>
  </div>;
}
