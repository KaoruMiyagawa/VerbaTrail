import { getApiBaseUrl } from '../api/client';
import type { CrossSkillHypothesis, ErrorMemory, MemoryEvidence, MemoryReference } from '../api/learnerModel';
import './learnerMemory.css';

export const skillNames: Record<string, string> = { listening: '听力', speaking: '口语', reading: '阅读', writing: '写作' };
const states = {
  insufficient_evidence: '证据不足', candidate_weakness: '候选薄弱点', supported_weakness: '多次证据支持',
  improvement_observed: '观察到改善', transfer_verified: '独立迁移验证通过',
};
const retention = {
  unverified: '', pending_delayed_review: '待延迟复习验证', delayed_review_supported: '已获得延迟复习证据',
};
const stages = {
  answer: '原始作答', diagnosis: '诊断', followup: '追问', practice: '专项训练',
  revision: '修订评价', transfer: '迁移', delayed_review: '延迟复习',
};
const methods = {
  objective_answer: '客观作答', self_report: '学生自述', rule_observation: '规则观察', model_inference: '模型推断',
};
const effects: Partial<Record<MemoryEvidence['effect'], string>> = {
  supports: '支持当前假设', contradicts: '削弱当前假设',
};
const sourceNames: Record<string, string> = {
  attempt: '原始作答', decision_event: '教学记录', hypothesis: '候选原因', evidence_link: '诊断依据',
  review_item: '复习记录', listening_probe: '听力追问', listening_practice: '精听练习', listening_transfer: '听力独立迁移',
  assessment_writing_submission: '正式写作', writing_diagnostic_decision: '写作诊断', writing_excerpt: '作文片段',
  writing_followup_response: '学生补充说明', writing_practice: '写作训练', writing_practice_revision: '正式修订',
  writing_evaluation: '语义评价', writing_transfer_response: '迁移作答',
  local_recording: '本机录音', local_rehearsal: '本机重新口述', local_transfer: '本机迁移录音',
};
const formatTime = (date: string) => new Date(date).toLocaleString('zh-CN', { dateStyle: 'medium', timeStyle: 'short' });
const anchor = (id: string) => 'memory-' + id;

function EvidenceReference({ reference }: { reference: MemoryReference }) {
  const start = reference.start_seconds;
  const end = reference.end_seconds;
  const segment = start != null && end != null ? `#t=${start},${end}` : '';
  const audio = reference.audio_url?.startsWith('/audio/listening/')
    ? new URL(reference.audio_url + segment, (getApiBaseUrl() || window.location.origin) + '/').href : null;
  return <li>
    <span title={reference.id}>{sourceNames[reference.kind] ?? '来源记录'}</span>
    {reference.content_version && <small> · {reference.content_version}</small>}
    {start != null && end != null && <small> · {start.toFixed(1)}–{end.toFixed(1)} 秒</small>}
    {reference.quote && <blockquote>{reference.quote}</blockquote>}
    {audio && <audio controls preload="none" src={audio} aria-label="听力证据音频" />}
    <details className="learner-memory-reference"><summary>追溯编号</summary>
      <small>{reference.id}{reference.item_id && ' / ' + reference.item_id}</small>
    </details>
  </li>;
}

function HistoryEvent({ event }: { event: MemoryEvidence }) {
  const validity = { invalidated: '已失效', review_required: '待复核', superseded: '已被新核对稿替代' }[event.validity];
  return <li className="learner-memory-event">
    <div className="learner-memory-meta"><strong>{stages[event.stage]}</strong><span>{methods[event.method]}</span>
      {event.observed_at ? <time dateTime={event.observed_at}>{formatTime(event.observed_at)}</time> : <span>原记录未标时间</span>}
      {validity && <span className="learner-memory-flag">{validity}</span>}
    </div>
    <p>{event.observation}</p>
    {effects[event.effect] && <p className="focus-help">{effects[event.effect]}</p>}
    {event.uncertainty && <p className="focus-help">{event.uncertainty}</p>}
    <p className="focus-help">按当前有效证据回看 · {states[event.state_after]}{retention[event.retention_after] && ' · ' + retention[event.retention_after]}</p>
    {event.validity_history?.length ? <details className="focus-disclosure"><summary>证据有效性变更</summary>
      <ul className="learner-memory-references">{event.validity_history.map(change => <li key={change.id}>
        <time dateTime={change.audited_at}>{formatTime(change.audited_at)}</time> · {change.reason}</li>)}</ul>
    </details> : null}
    <details className="focus-disclosure"><summary>查看原始证据</summary>
      <ul className="learner-memory-references">{event.references.map((ref, index) =>
        <EvidenceReference key={`${ref.kind}:${ref.id}:${index}`} reference={ref} />)}</ul>
    </details>
  </li>;
}

function MemoryRow({ row }: { row: ErrorMemory }) {
  const history = [...row.history].reverse();
  return <article className="learner-memory-row" id={anchor(row.id)}>
    <div className="learner-memory-meta"><span>{skillNames[row.skill]}</span><span className="focus-state-tag">{states[row.state]}</span>
      {retention[row.retention] && <span className="focus-state-tag">{retention[row.retention]}</span>}
      {row.skill === 'speaking' && <span>本机证据</span>}
    </div>
    <h5>{row.label}</h5>
    <p>{row.uncertainty}</p>
    <p className="learner-memory-next"><strong>下一步</strong> {row.next_step}</p>
    <details className="focus-disclosure">
      <summary>证据与历史（{history.length}）</summary>
      <p className="focus-help">相关原始作答 {row.occurrence_count} 次，当前有 {row.independent_support_count} 份独立支持。
        {!!row.independent_counter_count && ` 另有 ${row.independent_counter_count} 份可核对的反证。`}
        {row.first_seen && ' 最早 ' + formatTime(row.first_seen) + '。'}
        {row.last_seen && row.last_seen !== row.first_seen && ' 最近 ' + formatTime(row.last_seen) + '。'}</p>
      <ol className="learner-memory-history">{history.map(event => <HistoryEvent key={event.id} event={event} />)}</ol>
    </details>
  </article>;
}

export function LearnerMemory({ memory, hypotheses, localUnavailable }: {
  memory: ErrorMemory[]; hypotheses: CrossSkillHypothesis[]; localUnavailable: boolean;
}) {
  const byId = new Map(memory.map(row => [row.id, row]));
  const groups = [
    { title: '当前需要关注', rows: memory.filter(row => row.state === 'candidate_weakness' || row.state === 'supported_weakness') },
    { title: '最近观察到的改善', rows: memory.filter(row => row.state === 'improvement_observed') },
    { title: '验证与复习', rows: memory.filter(row => row.state === 'insufficient_evidence' || row.state === 'transfer_verified') },
  ];
  return <section className="learner-memory" aria-labelledby="learner-memory-title">
    <h3 id="learner-memory-title">错误记忆</h3>
    {localUnavailable && <p role="status">本机口语记录暂时无法读取。</p>}
    {!memory.length && <p>完成练习或错题教学后，这里会显示可核对的证据。</p>}
    {groups.filter(group => group.rows.length).map(group => <section key={group.title} className="learner-memory-group">
      <h4>{group.title}</h4>
      {[...group.rows].sort((left, right) =>
        (right.history[right.history.length - 1]?.observed_at ?? right.last_seen ?? '').localeCompare(
          left.history[left.history.length - 1]?.observed_at ?? left.last_seen ?? '')).map(row => <MemoryRow key={row.id} row={row} />)}
    </section>)}
    {hypotheses.length > 0 && <section className="learner-memory-group">
      <h4>待验证的跨技能关联</h4>
      {hypotheses.map(hypothesis => <article className="learner-memory-row" key={hypothesis.id}>
        <h5>{hypothesis.label}</h5><p>{hypothesis.next_step}</p>
        <ul className="learner-memory-related">{hypothesis.memory_ids.map(id => {
          const row = byId.get(id);
          return row && <li key={id}><a href={'#' + encodeURIComponent(anchor(id))}>{skillNames[row.skill]} · {row.label}</a></li>;
        })}</ul>
      </article>)}
    </section>}
  </section>;
}
