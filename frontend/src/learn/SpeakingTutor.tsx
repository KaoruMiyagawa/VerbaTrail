import { useEffect, useRef, useState } from 'react';
import {
  assignSpeakingTransfer, observeSpeech, skillForPrompt, SPEAKING_SKILLS,
  type Observation, type SpeakingSkill, type TrainingTake, type TranscriptRecord, type TutorPrompt, type TutorRecord,
} from './speakingTutorModel';
import { listSpeakingTutorials, saveSpeakingTutorial } from './speakingStorage';
import { replaySpeakingRange, SpeakingPlayback, SpeakingTranscriptPanel, speakingTime } from './SpeakingTranscriptPanel';
import { CaptureTake, SpeakingPreparation, SpeakingQuestion } from './SpeakingCapture';

const SKILLS = Object.keys(SPEAKING_SKILLS) as SpeakingSkill[];
const LABELS = { candidate: '待核对', observed: '已观察到线索', insufficient: '证据有限' };
type ProbeAnswer = NonNullable<TutorRecord['probe']>['answer'];

function ObservationContent({ item }: { item: Observation }) {
  return <>
    <p><strong>{LABELS[item.status]}</strong> · {item.detail}</p>
    {item.quote && <blockquote className="speaking-quote" lang="en">{item.quote}</blockquote>}
  </>;
}

function PauseEvidence({ blob, observation }: { blob: Blob; observation: Observation }) {
  const player = useRef<HTMLAudioElement>(null);
  const [error, setError] = useState('');
  const range = observation.range;
  if (!range) return null;
  return <div>
    <SpeakingPlayback blob={blob} label="停顿证据录音" player={player} onError={() => setError('无法播放停顿证据。')} />
    <button type="button" className="focus-button-quiet" onClick={() => {
      void replaySpeakingRange(player, { start: Math.max(0, range.start - .5), end: range.end + .5 })
        .catch(() => setError('无法回听停顿片段。'));
    }}>回听停顿 {speakingTime(range.start)}–{speakingTime(range.end)}</button>
    {error && <p role="alert">{error}</p>}
  </div>;
}

function Followup({ prompt, observations, saving, onSave }: {
  prompt: TutorPrompt;
  observations: Observation[];
  saving: boolean;
  onSave: (skill: SpeakingSkill, answer: ProbeAnswer) => void;
}) {
  const [skill, setSkill] = useState<SpeakingSkill>(observations.find(item => item.status === 'candidate')?.skill ?? 'detail');
  const [answer, setAnswer] = useState<ProbeAnswer | ''>('');
  const choices: [ProbeAnswer, string][] = [
    ['expression', '回听后，我想练习这里的表达'],
    ['recognition', '这段文字与录音不符，我要重新核对'],
    ['unsure', '还无法区分，我愿意先做探索性训练'],
  ];
  return <section className="focus-card speaking-card" aria-labelledby="speaking-probe-title">
    <h3 id="speaking-probe-title">区分性追问</h3>
    <label>选择要核对的表达技能
      <select value={skill} disabled={saving} onChange={event => { setSkill(event.target.value as SpeakingSkill); setAnswer(''); }}>
        {SKILLS.map(key => <option key={key} value={key}>{skillForPrompt(prompt, key).name}</option>)}
      </select>
    </label>
    <fieldset disabled={saving} className="speaking-probe">
      <legend>{skillForPrompt(prompt, skill).probe}</legend>
      {choices.map(([key, label]) => <label key={key} className="speaking-check">
        <input type="radio" name="speaking-probe-answer" checked={answer === key} onChange={() => setAnswer(key)} />
        {label}
      </label>)}
    </fieldset>
    <button type="button" className="focus-button" disabled={!answer || saving}
      onClick={() => { if (answer) onSave(skill, answer); }}>保存追问回答</button>
  </section>;
}

export function SpeakingTutor({ record, blob, onUpdate, onClose, onBusyChange }: {
  record: TutorRecord;
  blob: Blob;
  onUpdate: (record: TutorRecord) => void;
  onClose: () => void;
  onBusyChange?: (working: boolean) => void;
}) {
  const [plan, setPlan] = useState(record.plan ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [capturing, setCapturing] = useState(false);
  const inFlight = useRef(false);
  const working = saving || capturing;
  useEffect(() => {
    onBusyChange?.(working);
    return () => onBusyChange?.(false);
  }, [working, onBusyChange]);
  const observations = record.initial.review ? observeSpeech(record.prompt, record.initial) : [];
  const needsCorrection = record.probe?.answer === 'recognition';
  const focus = record.probe?.skill;
  const training = focus && !needsCorrection ? skillForPrompt(record.prompt, focus) : undefined;
  const migration = record.transfer;
  const transferTake = migration?.take;
  const rehearsal = record.rehearsal;

  async function save(change: Partial<TutorRecord>) {
    if (inFlight.current) throw new Error('A speaking update is pending');
    inFlight.current = true;
    setSaving(true);
    setError('');
    try {
      const next = { ...record, ...change, revision: record.revision + 1 };
      await saveSpeakingTutorial(next);
      onUpdate(next);
    } catch (cause) {
      setError('教学进度未保存。若已在其他窗口修改，请重新进入本条教学。');
      throw cause;
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  }

  const updateInitial = (initial: TranscriptRecord) => save({ initial });
  const setRehearsal = (take: TrainingTake) => save({ rehearsal: take });
  const saveTransferTake = (take: TrainingTake) => migration
    ? save({ transfer: { ...migration, take } })
    : Promise.reject(new Error('Transfer question is missing'));

  async function openTransfer() {
    if (!focus || saving || migration || !record.rehearsal?.transcript.review) return;
    try {
      const history = await listSpeakingTutorials(record.learnerId);
      const seen = history.flatMap(item => item.transfer ? [item.transfer.prompt.id] : []);
      const prompt = assignSpeakingTransfer(focus, seen, record.prompt);
      if (prompt) await save({ transfer: { prompt } });
      else setError('这台设备的独立迁移主题已全部使用。原有训练和证据仍可回看。');
    } catch { setError('未能准备新的迁移题目，请重试。'); }
  }

  function compare(take: TrainingTake, prompt = record.prompt) {
    return observeSpeech(prompt, take.transcript).find(item => item.skill === focus);
  }

  const baseline = observations.find(item => item.skill === focus);
  const practice = rehearsal?.transcript.review ? compare(rehearsal) : undefined;
  const transfer = transferTake?.transcript.review && migration ? compare(transferTake, migration.prompt) : undefined;

  return <div className="speaking-tutor" aria-label="自适应口语教学">
    <section className="focus-card speaking-card" aria-labelledby="speaking-tutor-title">
      <div className="speaking-tutor-header">
        <h2 id="speaking-tutor-title">自适应口语教学</h2>
        <button type="button" className="focus-button-quiet" disabled={working} onClick={onClose}>收起口语教学</button>
      </div>
      <SpeakingQuestion text={record.prompt.text} cues={record.prompt.cues} />
      <p>以下按录音和核对稿提供练习反馈。发音质量及 IELTS 分数需要另行评估。</p>
      {error && <p role="alert" className="focus-notice danger">{error}</p>}
      {needsCorrection && <p role="status">这次追问指向识别偏差。请回听并保存更新后的核对稿，再继续诊断。</p>}
      <SpeakingTranscriptPanel blob={blob} record={record.initial} label="正式回答" reviewAction="确认正式回答并查看诊断"
        locked={!!record.probe && !needsCorrection}
        key={needsCorrection ? 'correction' : 'initial'}
        onOriginal={original => updateInitial({ ...record.initial, original })}
        onReview={review => save({
          initial: { ...record.initial, review }, probe: undefined,
          earlierReviews: record.initial.review ? [...(record.earlierReviews ?? []), record.initial.review] : record.earlierReviews,
        })} />
    </section>
    {observations.length > 0 && !needsCorrection && <section className="focus-card speaking-card" aria-labelledby="speaking-diagnosis-title">
      <h3 id="speaking-diagnosis-title">证据诊断</h3>
      <p>以下提示以你核对过的逐字稿为依据。每条线索都可以结合原录音复核。</p>
      {observations.map(item => <article className="speaking-observation" key={item.skill}>
        <h4>{skillForPrompt(record.prompt, item.skill).name}</h4>
        <ObservationContent item={item} />
        {item.range && <PauseEvidence blob={blob} observation={item} />}
      </article>)}
    </section>}
    {observations.length > 0 && !record.probe && <Followup prompt={record.prompt} observations={observations} saving={saving}
      onSave={(skill, answer) => { void save({ probe: { skill, answer } }).catch(() => undefined); }} />}
    {training && <section className="focus-card speaking-card" aria-labelledby="speaking-training-title">
      <h3 id="speaking-training-title">专项训练 · {training.name}</h3>
      {record.probe?.answer === 'unsure' && <p>错误原因仍待核对，本步作为探索性训练。</p>}
      {migration ? <details><summary>查看训练要求和要点</summary><p>{training.training}</p><p>{record.plan}</p></details>
        : <><p>{training.training}</p>
          {record.plan ? <blockquote className="speaking-quote">{record.plan}</blockquote> : <>
            <label>训练要点<textarea rows={3} value={plan} maxLength={1500} onChange={event => setPlan(event.target.value)} /></label>
            <button type="button" className="focus-button-secondary" disabled={saving || !plan.trim()}
              onClick={() => void save({ plan: plan.trim() }).catch(() => undefined)}>保存训练要点</button>
          </>}
        </>}
      {record.plan && !rehearsal && <CaptureTake label="开始重新口述" disabled={saving}
        maxSeconds={record.prompt.part === 2 ? 120 : undefined} onBusyChange={setCapturing}
        onCapture={take => setRehearsal({ ...take, transcript: {} })} />}
      {rehearsal && <SpeakingTranscriptPanel blob={rehearsal.blob} label="训练重述" record={rehearsal.transcript}
        reviewAction="保存训练重述" locked={!!migration}
        onOriginal={original => setRehearsal({ ...rehearsal, transcript: { original } })}
        onReview={review => setRehearsal({ ...rehearsal, transcript: { ...rehearsal.transcript, review } })} />}
      {rehearsal?.transcript.review && !migration && <button type="button" className="focus-button" disabled={saving}
        onClick={() => void openTransfer()}>领取独立迁移题</button>}
    </section>}
    {migration && <section className="focus-card speaking-card" aria-labelledby="speaking-transfer-title">
      <h3 id="speaking-transfer-title">独立口语迁移</h3>
      <SpeakingQuestion text={migration.prompt.text} cues={migration.prompt.cues} />
      {!transferTake && (migration.prompt.part === 2
        ? <SpeakingPreparation seconds={60} endsAt={migration.prepEndsAt} disabled={saving}
            onPrepare={() => void save({ transfer: { ...migration, prepEndsAt: Date.now() + 60_000 } }).catch(() => undefined)}>
            {ready => <CaptureTake label="开始独立迁移录音" disabled={saving || !ready} maxSeconds={120}
              onBusyChange={setCapturing} onCapture={take => saveTransferTake({ ...take, transcript: {} })} />}
          </SpeakingPreparation>
        : <CaptureTake label="开始独立迁移录音" disabled={saving} onBusyChange={setCapturing}
            onCapture={take => saveTransferTake({ ...take, transcript: {} })} />)}
      {transferTake && <SpeakingTranscriptPanel blob={transferTake.blob} label="独立迁移" record={transferTake.transcript}
        reviewAction="提交独立迁移并比较" locked={!!transferTake.transcript.review}
        onOriginal={original => saveTransferTake({ ...transferTake, transcript: { original } })}
        onReview={review => saveTransferTake({ ...transferTake, transcript: { ...transferTake.transcript, review } })} />}
      {baseline && transfer && <section className="speaking-comparison" aria-label="迁移证据比较">
        <h4>迁移证据比较 · {training?.name}</h4>
        <div className="speaking-comparison-grid">
          <article><h5>原始正式回答</h5><ObservationContent item={baseline} /></article>
          {practice && <article><h5>训练重述</h5><ObservationContent item={practice} /></article>}
          <article><h5>独立迁移回答</h5><ObservationContent item={transfer} /></article>
        </div>
        <p>比较只对应本次可观察到的证据。长期掌握需要在相隔一段时间的新问题中复查。</p>
      </section>}
    </section>}
  </div>;
}
