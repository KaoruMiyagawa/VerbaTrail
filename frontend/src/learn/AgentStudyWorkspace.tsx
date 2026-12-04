import { useCallback, useState } from 'react';
import { getExamProfile } from '../api/exams';
import { getLearnerModel } from '../api/learnerModel';
import type { WorkspaceId } from '../app-shell/navigation';
import { useApiResource } from '../learning-workspace/useApiResource';
import { speakingMemory } from '../profile-workspace/speakingMemory';
import { AdaptiveStudyPanel } from './AdaptiveStudyPanel';
import { ExamGoalSettings } from './ExamGoalSettings';
import { learnerEvidenceLevel, skillLabels, tutoringFocus } from './ieltsTutor';
import { listRecordings, listSpeakingTutorials } from './speakingStorage';
import { STUDY_LEARNER } from './studyHandoff';

type Navigate = (workspace: WorkspaceId) => void;

function TutorBrief({ onNavigate, onGoalSaved }: { onNavigate: Navigate; onGoalSaved: () => void }) {
  const load = useCallback(async (signal: AbortSignal) => {
    const [profile, model, localSpeaking] = await Promise.all([
      getExamProfile(STUDY_LEARNER, signal),
      getLearnerModel(STUDY_LEARNER, signal),
      Promise.all([listSpeakingTutorials(STUDY_LEARNER), listRecordings(STUDY_LEARNER)])
        .then(([tutorials, recordings]) => speakingMemory(STUDY_LEARNER, tutorials, recordings.map(item => item.metadata)))
        .catch(() => []),
    ]);
    return { profile, model, localSpeaking };
  }, []);
  const overview = useApiResource(load);
  const data = overview.state.status === 'idle' ? undefined : overview.state.data;
  const target = data?.profile.selection_persisted ? data.profile.target_overall_band : null;
  const focus = tutoringFocus([...(data?.model.error_memory ?? []), ...(data?.localSpeaking ?? [])]);
  const localSpeakingEvidence = data?.localSpeaking.some(row => row.history.some(event => event.validity === 'eligible'));
  const evidence = Object.entries(skillLabels).map(([skill, label]) => {
    const level = learnerEvidenceLevel(data?.model.skills.find(item => item.skill_id === skill));
    const band = data?.profile.actual_level_status === 'assessed' ? data.profile.current_skill_bands[skill] : null;
    return { skill, label, band, level: skill === 'speaking' && localSpeakingEvidence && level === '待了解' ? '有本机训练证据' : level };
  });

  return <details className="tutor-brief focus-disclosure">
    <summary className="tutor-brief-summary">
      <strong>我的备考基础</strong>
      <span>{target != null ? `目标 Band ${target.toFixed(1)}` : '当前表现与目标'}</span>
    </summary>
    {overview.state.status === 'loading' && <p role="status">正在读取你已有的学习证据…</p>}
    {overview.state.status === 'error' && <p role="alert">暂时无法读取学习证据。 <button className="focus-button-quiet" onClick={() => void overview.retry()}>重试</button></p>}
    {data && <>
      {data.profile.exam_date && <p><time dateTime={data.profile.exam_date}>考试日 {data.profile.exam_date}</time></p>}
      <dl className="tutor-evidence" aria-label="四科技能的学习证据">
        {evidence.map(item => <div key={item.skill}>
          <dt>{item.label}</dt><dd>{item.band != null ? `Band ${item.band.toFixed(1)}` : item.level}</dd>
        </div>)}
      </dl>
      {focus ? <div className="tutor-focus">
        <h3>{focus.state === 'supported_weakness' ? '已有证据的薄弱点' : focus.state === 'improvement_observed' ? '最近观察到改善' : '仍需核对'}</h3>
        <p><strong>{focus.label}</strong></p>
        <p>{focus.next_step}</p>
      </div> : <div className="tutor-focus">
        <h3>{evidence.some(item => item.level === '待了解') ? '先了解你的起点' : '用新题检验已有方法'}</h3>
        <p>{evidence.some(item => item.level === '待了解') ? '有些技能还缺少作答证据。先做初评，老师才能把时间用在最需要练的地方。' : '已有作答记录。下一课会结合近期表现，安排诊断、训练或独立新题。'}</p>
        {evidence.some(item => item.level === '待了解') && <button type="button" className="focus-button-quiet" onClick={() => onNavigate('assessment')}>开始四科初评</button>}
      </div>}
    </>}
    <ExamGoalSettings onProfileSaved={() => { void overview.retry(); onGoalSaved(); }} />
  </details>;
}

export function AgentStudyWorkspace({ onNavigate, demo, onUseReal }: {
  onNavigate: Navigate;
  demo: boolean;
  onUseReal: () => void;
}) {
  const [goalRevision, setGoalRevision] = useState(0);
  return <div className="learn-page study-destination agent-study-page">
    <header className="study-destination-header">
      <h1 data-workspace-heading tabIndex={-1}>Agent 学习</h1>
      <p>按你的雅思目标和作答记录安排练习。做完一起看证据，再决定怎么练。</p>
    </header>
    {demo ? <section className="focus-card">
      <p>切换到真实模式后，老师会使用你自己的学习记录。</p>
      <button type="button" className="focus-button" onClick={onUseReal}>使用我的学习记录</button>
    </section> : <>
      <AdaptiveStudyPanel onNavigate={onNavigate} dedicated goalRevision={goalRevision} />
      <TutorBrief onNavigate={onNavigate} onGoalSaved={() => setGoalRevision(revision => revision + 1)} />
    </>}
    <button type="button" className="focus-button-quiet agent-study-plan-link" onClick={() => onNavigate('home')}>查看每日学习计划</button>
  </div>;
}
