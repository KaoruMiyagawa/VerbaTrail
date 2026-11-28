import { useEffect, useState } from 'react';
import { getApiBaseUrl } from '../api/client';
import { submitIndependentReview, submitReviewPractice, type LocalTransferSignal } from '../api/reviews';
import type { ReviewItem } from '../api/types';
import { CaptureTake } from '../learn/SpeakingCapture';
import { getReviewRecording, listRecordings, listSpeakingTutorials, saveReviewRecording } from '../learn/speakingStorage';
import { SpeakingTranscriptPanel } from '../learn/SpeakingTranscriptPanel';
import { observeSpeech, type TrainingTake, type TranscriptRecord } from '../learn/speakingTutorModel';

export const REVIEW_SKILLS: Record<string, string> = { reading: '阅读', listening: '听力', writing: '写作', speaking: '口语' };
export const REVIEW_STATES: Record<string, string> = {
  not_due: '尚未到期', waiting: '等待复习', passed_delayed: '本次保持验证通过',
  failed: '验证未通过', insufficient_evidence: '证据不足', material_unavailable: '无可用独立材料',
};

export async function localTransferSignals(learner: string): Promise<LocalTransferSignal[]> {
  const [records, audio] = await Promise.all([listSpeakingTutorials(learner), listRecordings(learner)]);
  const sources = new Map(audio.filter(item => item.blob.size > 0 && !item.pending)
    .map(item => [item.metadata.recording_id, item.metadata]));
  return records.flatMap(record => {
    const source = sources.get(record.recordingId);
    const target = record.probe?.skill;
    const transfer = record.transfer;
    const take = transfer?.take;
    if (!source || source.prompt_id !== record.prompt.id || source.prompt_version !== record.promptVersion ||
        !target || !record.plan || !record.rehearsal || !record.initial.review || record.initial.review.partial ||
        !transfer || transfer.prompt.id === record.prompt.id || !take || !take.blob.size ||
        !take.transcript.review || take.transcript.review.partial ||
        !observeSpeech(transfer.prompt, take.transcript).some(item => item.skill === target && item.status === 'observed')) return [];
    return [{ recording_id: record.recordingId, transfer_id: take.id, transfer_prompt_id: transfer.prompt.id, target }];
  }).slice(-500);
}

export function IndependentReview({ item, learner, onResult, busy }: {
  item: ReviewItem; learner: string; onResult: (item: ReviewItem) => Promise<void>; busy: boolean;
}) {
  const task = item.independent_task;
  const key = `verbatrail.review.draft:${learner}:${item.id}`;
  const [answer, setAnswer] = useState(() => localStorage.getItem(key) ?? '');
  const [take, setTake] = useState<TrainingTake | undefined>();
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');
  const [practice, setPractice] = useState('');
  const speaking = item.skill === 'speaking';
  const complete = item.status === 'completed';
  useEffect(() => {
    if (!speaking) return;
    let active = true;
    void getReviewRecording(learner, item.id).then(record => {
      if (active) setTake(record?.take);
    }).catch(() => { if (active) setError('无法读取本机复习录音。'); });
    return () => { active = false; };
  }, [item.id, learner, speaking]);

  async function store(next: TrainingTake) {
    await saveReviewRecording({ learnerId: learner, reviewId: item.id, take: next });
    setTake(next);
  }
  async function updateTranscript(transcript: TranscriptRecord) {
    if (take) await store({ ...take, transcript });
  }
  async function submit() {
    const response = speaking && take ? { recording_id: take.id } : { answer: answer.trim() };
    setWorking(true); setError('');
    try {
      const result = await submitIndependentReview(item.id, learner, response);
      localStorage.removeItem(key);
      await onResult(result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '复习提交失败。');
    } finally { setWorking(false); }
  }
  function change(value: string) {
    setAnswer(value);
    localStorage.setItem(key, value);
  }

  const audio = task?.audio_url ? new URL(task.audio_url +
    (task.start_seconds != null ? `#t=${task.start_seconds},${task.end_seconds}` : ''),
  (getApiBaseUrl() || window.location.origin) + '/').href : null;
  return <div className="focus-review-question">
    <p className="focus-review-meta">{REVIEW_SKILLS[item.skill ?? '']} · {REVIEW_STATES[item.review_state ?? '']}</p>
    <h3>{item.competency_label}</h3>
    <p>{item.trigger_reason}</p>
    {error && <p className="focus-notice danger" role="alert">{error}</p>}
    {task && <>
      {task.passage && <article className="wb-material" lang="en"><p>{task.passage}</p></article>}
      {audio && <audio controls preload="metadata" src={audio} aria-label="独立复习音频" />}
      <p lang="en">{task.prompt}</p>
      {task.cues?.length ? <ul lang="en">{task.cues.map(cue => <li key={cue}>{cue}</li>)}</ul> : null}
      {task.instruction && <p lang="en">{task.instruction}</p>}
    </>}
    {!complete && item.is_due && task && <>
      {speaking && !take && <CaptureTake label="开始独立复习录音" disabled={busy || working}
        maxSeconds={task.part === 2 ? 120 : 90} onCapture={value => store({ ...value, transcript: {} })} />}
      {!speaking && (task.options ? <fieldset disabled={busy || working}>
        <legend>选择答案</legend>
        {task.options.map(option => <label key={option} className="speaking-check">
          <input type="radio" name={key} checked={answer === option} onChange={() => change(option)} />
          {({ true: 'True', false: 'False', not_given: 'Not Given' } as Record<string, string>)[option] ?? option}
        </label>)}
      </fieldset> : <label>独立写作作答<textarea className="focus-textarea" value={answer}
        maxLength={10000} onChange={event => change(event.target.value)} disabled={busy || working} /></label>)}
      <button className="focus-button" type="button" disabled={busy || working || (speaking ? !take : !answer.trim())}
        onClick={() => void submit()}>提交独立复习</button>
    </>}
    {take && (!complete || item.local_recording_id === take.id) && <SpeakingTranscriptPanel
      blob={take.blob} record={take.transcript} label="本机独立复习" reviewAction="保存本机核对稿"
      onOriginal={original => updateTranscript({ ...take.transcript, original })}
      onReview={review => updateTranscript({ ...take.transcript, review })} />}
    {complete && <div role="status" className="focus-notice neutral">
      <strong>{REVIEW_STATES[item.review_state ?? '']}</strong>
      {item.evaluation_summary && <p>{item.evaluation_summary}</p>}
      {item.review_state === 'insufficient_evidence' && <p>作答已保存，目前缺少可核验的表达能力保持证据。</p>}
      {item.next_review_at && <p>下次复习 {new Date(item.next_review_at).toLocaleString('zh-CN')}</p>}
    </div>}
    {item.remediation_task && <details className="focus-disclosure">
      <summary>继续专项训练</summary>
      {item.remediation_task.passage && <article className="wb-material" lang="en">{item.remediation_task.passage}</article>}
      {item.remediation_task.audio_url && <audio controls preload="none" aria-label="专项训练音频"
        src={new URL(item.remediation_task.audio_url, (getApiBaseUrl() || window.location.origin) + '/').href} />}
      <p lang="en">{item.remediation_task.prompt}</p>
      {item.remediation_feedback ? <p role="status">{item.remediation_feedback}</p> : <>
        <fieldset disabled={working}>
          <legend>选出专项训练答案</legend>
          {item.remediation_task.options?.map(option => <label key={option} className="speaking-check">
            <input type="radio" name={key + ':practice'} checked={practice === option} onChange={() => setPractice(option)} />
            {({ true: 'True', false: 'False', not_given: 'Not Given' } as Record<string, string>)[option] ?? option}
          </label>)}
        </fieldset>
        <button className="focus-button" disabled={working || !practice} onClick={() => {
          setWorking(true); setError('');
          void submitReviewPractice(item.id, learner, practice).then(onResult)
            .catch(cause => setError(cause instanceof Error ? cause.message : '训练提交失败。'))
            .finally(() => setWorking(false));
        }}>提交专项训练</button>
      </>}
    </details>}
    {!task && item.message && <p role="status">{item.message}</p>}
    {!!item.training_evidence?.length && <details className="focus-disclosure">
      <summary>查看训练和迁移证据</summary>
      <p>源记录与这次复习关联，详细变化可在学习档案查看。</p>
      <ul>{item.training_evidence.map(ref => <li key={ref.kind + ':' + ref.id} title={ref.id}>
        {({ attempt: '正式原始作答', decision_event: '训练或迁移记录', listening_practice: '专项精听',
          listening_transfer: '独立听力迁移', writing_practice_revision: '正式写作修订',
          writing_transfer_response: '独立写作迁移', speaking_practice: '原始口语练习',
          speaking_local_transfer: '本机独立口语迁移' } as Record<string, string>)[ref.kind] ?? '关联学习证据'}
      </li>)}</ul>
    </details>}
  </div>;
}
