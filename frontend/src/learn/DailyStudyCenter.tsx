import { useEffect, useRef, useState } from 'react';
import type { WorkspaceId } from '../app-shell/navigation';
import { MobileDisclosure } from '../app-shell/MobileDisclosure';
import { refreshDaily, updateDailyTask, type DailyPlan, type DailyPreferences, type TaskIntent } from '../api/dailyStudy';
import type { StudySkill } from '../api/studyAgent';
import { localTransferSignals } from '../review-workspace/IndependentReview';
import { ACTIVE_DAILY, ACTIVE_STUDY, STUDY_LEARNER, openStudyTask, studySpeakingState } from './studyHandoff';

const skills = { reading: '阅读', listening: '听力', writing: '写作', speaking: '口语' };
const skillOptions = Object.keys(skills) as StudySkill[];
const displayTime = (seconds: number) => `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
const shortDate = new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric' });
const defaults = (): DailyPreferences => ({
  daily_minutes: 15, preferred_skills: [], utc_offset_minutes: -new Date().getTimezoneOffset(), allow_model: false,
});

async function signals(includeReview = true) {
  const [speaking, review] = await Promise.all([studySpeakingState().catch(() => []),
    includeReview ? localTransferSignals(STUDY_LEARNER).catch(() => []) : Promise.resolve([])]);
  return { speaking, review_signals: review.slice(0, 250) };
}

function activePointer() {
  try {
    return JSON.parse(localStorage.getItem(ACTIVE_DAILY) ?? 'null') as { id: string; workspace: WorkspaceId } | null;
  } catch { return null; }
}

function clearDailyPointer() {
  if (localStorage.getItem(ACTIVE_DAILY)) {
    localStorage.removeItem(ACTIVE_DAILY);
    localStorage.removeItem(ACTIVE_STUDY);
  }
}

export function DailyStudyCenter({ onNavigate }: { onNavigate: (workspace: WorkspaceId) => void }) {
  const [plan, setPlan] = useState<DailyPlan | null>(null);
  const [draft, setDraft] = useState<DailyPreferences>(defaults);
  const [adjust, setAdjust] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const running = useRef(false);

  function run(action: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setBusy(true); setError('');
    void action().catch(cause => setError(cause instanceof Error ? cause.message : '无法读取每日计划。'))
      .finally(() => { running.current = false; setBusy(false); });
  }
  function load(next?: DailyPreferences) {
    run(async () => {
      const loaded = await refreshDaily(STUDY_LEARNER, await signals(), next);
      setPlan(loaded);
      setDraft(loaded.preferences);
      if (next) setAdjust(false);
    });
  }
  useEffect(() => { load(); }, []);

  function apply(intent: TaskIntent, navigate = false) {
    run(async () => {
      const updated = await updateDailyTask(STUDY_LEARNER, intent, await signals());
      setPlan(updated);
      if (navigate && updated.active?.decision?.state === 'running' && updated.active.status === 'active') {
        const destination = await openStudyTask(updated.active.decision);
        localStorage.setItem(ACTIVE_DAILY, JSON.stringify({ id: updated.active.id, workspace: destination }));
        onNavigate(destination);
      }
    });
  }
  const first = plan?.slots[0];
  const featured = plan?.active?.candidate ?? first?.candidate;
  const firstMinutes = plan?.active ? undefined : first?.estimated_minutes;
  const progress = plan && <div className="daily-study-progress">
    <p className="daily-study-metrics"><span>今日已完成 {plan.completed.length} 项</span>
      <span>实际学习 {displayTime(plan.actual_seconds)}</span><span>每日预算 {plan.budget_minutes} 分钟</span></p>
    <progress aria-label="今日实际学习时间" value={Math.min(plan.actual_seconds, plan.budget_minutes * 60)}
      max={Math.max(1, plan.budget_minutes * 60)} />
  </div>;
  return <section className="focus-card focus-card-quiet daily-study-card" aria-labelledby="daily-study-title">
    <div className="focus-review-section-heading daily-study-heading">
      <div><h2 id="daily-study-title">每日学习中心</h2>{plan && <p>{plan.day} · {plan.reason}</p>}</div>
      <button className="focus-button-quiet" onClick={() => setAdjust(value => !value)} aria-expanded={adjust} disabled={busy}>调整计划</button>
    </div>
    {!plan && busy && <p className="daily-study-loading" role="status">正在读取学习计划…</p>}
    {error && <p role="alert">{error} <button className="focus-button-quiet" onClick={() => load()}>刷新今日计划</button></p>}
    {plan && <>
      <div className="daily-study-feature">
        <div className="daily-study-feature-meta">
          <span>{plan.active ? '继续学习' : featured ? '下一项练习' : '今日计划'}</span>
          <time dateTime={plan.day}>{shortDate.format(new Date(`${plan.day}T00:00:00`))}</time>
        </div>
        {featured && <div className="daily-study-feature-title">
          <p>{skills[featured.skill]}{firstMinutes != null && ` · ${firstMinutes} 分钟`}</p>
          <h3>{featured.title}</h3>
        </div>}
        {plan.active ? <article className="focus-card daily-study-active">
          <h3>{plan.active.candidate.title}</h3>
          <p>{plan.active.status === 'paused' ? '已暂停，可从原任务继续。' : '原任务可继续。'}
            {' '}今日已用 {displayTime(plan.active.actual_seconds)}</p>
          <button className="focus-button" disabled={busy || !plan.remaining_seconds} onClick={() =>
            plan.active && apply({ action: 'resume', task_id: plan.active.id }, true)}>继续任务</button>
          <button className="focus-button-quiet" disabled={busy || plan.active.status === 'assigning'} onClick={() =>
            plan.active && apply({ action: 'skip', task_id: plan.active.id, foreground: false })}>跳过当前任务</button>
        </article> : first ? <div className="focus-actions">
          <button className="focus-button" disabled={busy} onClick={() =>
            apply({ action: 'start', plan_id: plan.plan_id }, true)}>开始今日学习</button>
        </div> : <p className="daily-study-empty">
          {plan.remaining_seconds >= 60 ? '当前余量内暂无合适任务。' : '今日计划时间已用完。'}</p>}
      </div>
      {progress}
    </>}
    <MobileDisclosure label="查看今日计划">
      <div className="daily-study-mobile-controls">
        {plan && <p>{plan.reason}</p>}
        <button className="focus-button-quiet" onClick={() => setAdjust(value => !value)} aria-expanded={adjust} disabled={busy}>调整计划</button>
      </div>
      {adjust && <form onSubmit={event => { event.preventDefault(); load(draft); }}>
        <label>每日可用分钟 <input type="number" min={0} max={120} value={draft.daily_minutes}
          onChange={event => setDraft({ ...draft, daily_minutes: Number(event.target.value) })} required /></label>
        <fieldset><legend>技能偏好</legend>{skillOptions.map(skill => <label key={skill} className="speaking-check">
          <input type="checkbox" checked={draft.preferred_skills.includes(skill)} onChange={event => setDraft({
            ...draft, preferred_skills: event.target.checked ? [...draft.preferred_skills, skill] :
              draft.preferred_skills.filter(entry => entry !== skill),
          })} />{skills[skill]}
        </label>)}</fieldset>
        <label><input type="checkbox" checked={draft.allow_model} onChange={event => setDraft({ ...draft, allow_model: event.target.checked })} />
          允许 A1 使用模型比较候选任务</label>
        <div className="focus-actions"><button type="submit" className="focus-button" disabled={busy}>保存计划设置</button></div>
      </form>}
      {plan && <>
        {plan.focus[0] && <p>当前重点 {skills[plan.focus[0].skill]} · {plan.focus[0].label}</p>}
        {plan.slots.length > 0 && <ul className="focus-profile-list" aria-label="今日建议任务">
          {plan.slots.map(slot => <li className="focus-profile-topic" key={slot.candidate.id}>
            <strong>{skills[slot.candidate.skill]} · {slot.candidate.title}</strong>
            <p>预计 {slot.estimated_minutes} 分钟{slot.split && ` · 本次先做一段，完整任务预计 ${slot.candidate.minutes} 分钟`}</p>
            <p>{slot.candidate.reason}</p>
            <button className="focus-button-quiet" disabled={busy} onClick={() => apply({
              action: 'skip', plan_id: plan.plan_id, candidate_id: slot.candidate.id,
            })}>跳过此任务</button>
          </li>)}
        </ul>}
        {plan.completed.length > 0 && <details className="focus-disclosure"><summary>今日已完成</summary>
          <ul>{plan.completed.map(task => <li key={task.id}>{task.candidate.title} · {displayTime(task.actual_seconds)} · {task.result?.summary}</li>)}</ul>
        </details>}
        <details className="focus-disclosure"><summary>本周重点与阶段目标</summary>
          <p>{plan.week_start} 至 {plan.week_end} · {plan.stage_goal}</p>
          {plan.exam_date && <p>考试日期 {plan.exam_date}</p>}
          {plan.target_overall_band != null && <p>目标分数 {plan.target_overall_band}（学习目标）</p>}
          <ul>{plan.focus.map(entry => <li key={entry.skill + entry.label}>
            {skills[entry.skill]} · {entry.label} · {entry.next_step}
          </li>)}</ul>
        </details>
        <details className="focus-disclosure"><summary>到期及即将到期的复习</summary>
          {plan.reviews.length ? <ul>{plan.reviews.map(review => <li key={review.id}>
            {skills[review.skill]} · {review.target} · {new Date(review.scheduled_for).toLocaleString('zh-CN')}
            {' · '}{!review.available ? '证据或材料不可用' : review.due ? '已到期' : '即将到期'}
          </li>)}</ul> : <p>近期没有已安排的复习。</p>}
        </details>
        <details className="focus-disclosure"><summary>计划与调整历史</summary>
          <ul>{plan.history.map(row => <li key={row.id}>
            {row.day} · {row.reason} · {row.slots.length ? row.slots.map(slot => slot.candidate.title).join('、') : '当次无新增安排'}
            {row.completed_titles.length > 0 && <p>当天完成 {row.completed_titles.join('、')} · {displayTime(row.actual_seconds)}</p>}
          </li>)}</ul>
        </details>
      </>}
      <a className="focus-button-quiet" href="#free-study" onClick={clearDailyPointer}>自由学习</a>
    </MobileDisclosure>
  </section>;
}

export function DailyStudyJourney({ workspace, onNavigate }: {
  workspace: WorkspaceId; onNavigate: (workspace: WorkspaceId) => void;
}) {
  const pointer = activePointer();
  const id = pointer?.workspace === workspace ? pointer.id : null;
  const [message, setMessage] = useState('');
  const [ended, setEnded] = useState(false);
  const tracking = useRef(false);
  const returnHome = () => { clearDailyPointer(); onNavigate('home'); };
  useEffect(() => {
    setMessage(''); setEnded(false);
    if (!id) return;
    let mounted = true, freshForeground = true;
    const changed = () => { freshForeground = true; };
    document.addEventListener('visibilitychange', changed);
    async function pulse() {
      if (!id || tracking.current || document.visibilityState === 'hidden') return;
      tracking.current = true;
      try {
        const data = await signals(false);
        const result = await updateDailyTask(STUDY_LEARNER,
          { action: 'pulse', task_id: id, foreground: !freshForeground }, data);
        freshForeground = false;
        if (!mounted) return;
        if (result.active?.id !== id || result.active.status === 'paused') {
          setEnded(true);
          setMessage(result.active?.status === 'paused' ? (result.remaining_seconds ? '已暂停，可继续原任务。' :
            '今日时间已用完，任务进度已保留。') :
            result.completed.find(task => task.id === id)?.result?.summary ?? '已读取任务结果，今日计划已更新。');
          clearInterval(timer);
        } else {
          setMessage(`每日计划剩余 ${displayTime(result.remaining_seconds)}`);
        }
      } catch { /* The server only credits consecutive foreground heartbeats. */ }
      finally { tracking.current = false; }
    }
    const timer = window.setInterval(() => void pulse(), 5000);
    void pulse();
    return () => { mounted = false; clearInterval(timer); document.removeEventListener('visibilitychange', changed); };
  }, [id]);
  if (!id) return null;
  return <div className="focus-notice neutral">
    <span role="status">{message || '正在进行每日学习任务。'}</span>
    {ended ? <button className="focus-button-quiet" onClick={returnHome}>查看今日计划</button> :
      <button className="focus-button-quiet" onClick={() => {
        void signals(false).then(data => updateDailyTask(STUDY_LEARNER, { action: 'pause', task_id: id }, data))
          .then(returnHome).catch(() => setMessage('暂时无法保存暂停状态，请重试。'));
      }}>暂停并返回今日计划</button>}
  </div>;
}
