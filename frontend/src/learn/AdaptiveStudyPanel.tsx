import { useEffect, useRef, useState } from 'react';
import type { WorkspaceId } from '../app-shell/navigation';
import { decideStudy, skipStudy, startStudy, studyHistory, syncStudy, type StudyCandidate, type StudyPlan } from '../api/studyAgent';
import { localTransferSignals } from '../review-workspace/IndependentReview';
import { ACTIVE_DAILY, ACTIVE_STUDY, OPEN_STUDY, STUDY_LEARNER, openStudyTask, studySpeakingState } from './studyHandoff';

const labels = { reading: '阅读', listening: '听力', writing: '写作', speaking: '口语' };
const actionNames = { collect_evidence: '收集证据', diagnose: '诊断', practice: '专项训练', transfer: '独立迁移', review: '延迟复习' };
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

function TaskCard({ candidate }: { candidate: StudyCandidate }) {
  return <>
    <p className="focus-review-meta">{labels[candidate.skill]} · {actionNames[candidate.action]} · 约 {candidate.minutes} 分钟</p>
    <h3>{candidate.title}</h3>
    <p>{candidate.reason}</p>
    {candidate.target && <p>关注 {candidate.target}</p>}
    {candidate.evidence.length > 0 && <details className="focus-disclosure"><summary>查看关联证据</summary>
      <ul>{candidate.evidence.map(id => <li key={id} title={id}>
        {candidate.evidence_notes[id] ?? '原学习记录可在学习档案中追溯。'}
      </li>)}</ul></details>}
  </>;
}

export function AdaptiveStudyPanel({ onNavigate }: { onNavigate: (workspace: WorkspaceId) => void }) {
  const [open, setOpen] = useState(() => sessionStorage.getItem(OPEN_STUDY) === 'open');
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
    const rows = await studyHistory(STUDY_LEARNER);
    setHistory(rows);
    let current = rows.find(isActive);
    if (current?.state === 'running') current = await syncStudy(STUDY_LEARNER, current.id, await localState());
    const saved = current ?? rows[0];
    setMinutes(saved?.minutes ?? 15);
    setAllow(saved?.allow_model ?? false);
    setPlan(current && isActive(current) ? current : await nextPlan(saved?.minutes ?? 15, saved?.allow_model ?? false));
  }
  useEffect(() => { if (open) void run(load); }, [open]);

  async function enter(candidateId: string) {
    if (!plan) return;
    const item = plan.state === 'running' ? plan : await startStudy(STUDY_LEARNER, plan.id, candidateId, await localState());
    setPlan(item);
    if (item.state === 'running') onNavigate(await openStudyTask(item));
    if (item.state === 'blocked') setError(item.result?.summary ?? '任务当前不可用。');
  }

  const current = plan?.candidates.find(candidate => candidate.id === (plan.action_id ?? plan.selected_id));
  return <section className="focus-card focus-card-quiet" aria-labelledby="adaptive-study-title">
    <h2 id="adaptive-study-title">智能学习</h2>
    {!open ? <button className="focus-button" onClick={() => {
      sessionStorage.setItem(OPEN_STUDY, 'open'); setOpen(true);
    }}>打开智能学习</button> : <>
      <div className="focus-actions">
        <label>可用分钟 <input type="number" min={1} max={120} value={minutes}
          disabled={busy} onChange={event => setMinutes(Number(event.target.value))} /></label>
        <label><input type="checkbox" checked={allow} disabled={busy} onChange={event => setAllow(event.target.checked)} /> 允许模型比较候选任务</label>
        <button className="focus-button-secondary" disabled={busy || !Number.isInteger(minutes) || minutes < 1 || minutes > 120}
          onClick={() => void run(async () => { setPlan(await nextPlan(minutes, allow)); setHistory(await studyHistory(STUDY_LEARNER)); })}>
          更新推荐
        </button>
      </div>
      {busy && <p role="status">正在读取证据或打开任务…</p>}
      {error && <p role="alert">{error}</p>}
      {plan && <p className="focus-help">{plan.mode === 'model' ? '模型决策' :
        '规则决策 · ' + (fallbacks[plan.model_audit.fallback ?? ''] ?? '已根据现有证据选择')}
        {!!plan.charged_tokens && ' · 本次记账 ' + plan.charged_tokens + ' tokens'}
        {!!plan.model_audit.daily_limit && ' · 每日预算 ' + plan.model_audit.daily_limit + ' tokens'}</p>}
      {current ? <>
        <TaskCard candidate={current} />
        <div className="focus-actions">
          <button className="focus-button" disabled={busy || !plan || !['recommended', 'running', 'starting'].includes(plan.state)}
            onClick={() => void run(() => enter(current.id))}>{plan?.state === 'running' ? '继续任务' : '开始学习'}</button>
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
    </>}
  </section>;
}

export function AdaptiveStudyJourney({ workspace, onNavigate }: {
  workspace: WorkspaceId; onNavigate: (workspace: WorkspaceId) => void;
}) {
  const [result, setResult] = useState('');
  const id = workspace === 'home' || localStorage.getItem(ACTIVE_DAILY) ? null : localStorage.getItem(ACTIVE_STUDY);
  useEffect(() => {
    setResult('');
    if (!id) return;
    let active = true, checking = false;
    async function check() {
      if (!active || checking || !id || document.visibilityState === 'hidden') return;
      checking = true;
      try {
        const plan = await syncStudy(STUDY_LEARNER, id, await localState());
        if (!active) return;
        if (plan.state === 'completed' || plan.state === 'blocked') {
          setResult(plan.result?.summary ?? '这项任务已有结果。');
          window.clearInterval(timer);
          await nextPlan(plan.minutes, plan.allow_model);
        }
      } catch { /* The active task remains recoverable through the home panel. */ }
      finally { checking = false; }
    }
    const timer = window.setInterval(() => void check(), 3000);
    void check();
    return () => { active = false; window.clearInterval(timer); };
  }, [id, workspace]);
  if (!id || !result) return null;
  return <div className="focus-notice success" role="status">
    {result}
    <button type="button" className="focus-button-quiet" onClick={() => {
      sessionStorage.setItem(OPEN_STUDY, 'open'); onNavigate('home');
    }}>查看智能学习下一步</button>
  </div>;
}
