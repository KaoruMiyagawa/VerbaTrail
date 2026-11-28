import type { CrossSkillHypothesis, ErrorMemory, MemoryEvidence, MemoryState } from '../api/learnerModel';
import type { SpeakingMetadata } from '../api/speaking';
import { observeSpeech, skillForPrompt, type Observation, type TranscriptRecord, type TutorPrompt, type TutorRecord } from '../learn/speakingTutorModel.ts';

type Signal = Observation & { kind: string };

function signalsFor(prompt: TutorPrompt, transcript: TranscriptRecord): Signal[] {
  return observeSpeech(prompt, transcript).flatMap(observation => {
    if (observation.skill !== 'delivery') return [{ ...observation, kind: observation.skill }];
    return [
      { ...observation, kind: 'audio_pause',
        status: observation.range ? 'candidate' : transcript.original?.speechDetected ? 'observed' : 'insufficient',
        detail: observation.range ? '本机语音活动检测记录了内部间隔，原因可回听核对。' : '可用音频未检出达到阈值的内部间隔。' },
      { ...observation, kind: 'word_repetition', range: undefined,
        status: observation.quote ? 'candidate' : transcript.review ? 'observed' : 'insufficient',
        detail: observation.quote ? '核对稿出现相邻重复词，需要通过原始录音确认。' : '核对稿未发现相邻重复词。' },
    ];
  });
}

function focusFor(record: TutorRecord, observation: Signal) {
  const { part, discussionFocus } = record.prompt;
  const skill = observation.skill;
  const competency = skill === 'detail' ? (part === 2 ? 'cue_coverage' : 'reason_development') : skill;
  if (skill === 'delivery') return { competency, cause: observation.kind,
    label: observation.kind === 'audio_pause' ? '口述中的停顿' : '相邻词语重复' };
  const cause = skill === 'detail' && part === 3 ? 'discussion_' + (discussionFocus ?? 'cause') :
    skill + '_part_' + (part ?? 1);
  return { competency, cause, label: skillForPrompt(record.prompt, skill).name };
}

/** Runs exclusively in the renderer. References carry IDs and versions, never transcript text or blobs. */
export function speakingMemory(learner: string, records: TutorRecord[], metadata: SpeakingMetadata[]): ErrorMemory[] {
  const recordings = new Map(metadata.filter(item => item.learner_id === learner).map(item => [item.recording_id, item]));
  const groups = new Map<string, ErrorMemory>();
  for (const record of records) {
    const source = recordings.get(record.recordingId);
    if (record.learnerId !== learner || !source || source.prompt_id !== record.prompt.id ||
        source.prompt_version !== record.promptVersion || !record.initial.review) continue;

    const root = { kind: 'local_recording', id: record.recordingId, content_version: record.promptVersion,
      item_id: record.prompt.id };
    const reviews = [...(record.earlierReviews ?? []), record.initial.review];
    const latest = record.initial.review;
    const original = signalsFor(record.prompt, record.initial);
    const observations = reviews.map(review => signalsFor(record.prompt, { ...record.initial, review }));
    for (const baseline of original) {
      const { skill } = baseline;
      const earlier = observations.some(items => items.some(item => item.kind === baseline.kind && item.status === 'candidate'));
      const chosen = record.probe?.skill === skill;
      if (!earlier && (!chosen || skill === 'delivery')) continue;
      const { competency, cause, label } = focusFor(record, baseline);
      const id = ['speaking', competency, cause].join(':');
      const group = groups.get(id) ?? {
        id, skill: 'speaking', competency, cause, label, first_seen: null, last_seen: null, occurrence_count: 0,
        independent_support_count: 0, state: 'insufficient_evidence', retention: 'unverified', history: [],
        uncertainty: '本机规则只能定位可核对的表达线索。是否影响理解仍需回听。',
        next_step: skillForPrompt(record.prompt, skill).training,
      };
      groups.set(id, group);
      function add(key: string, observedAt: string, stage: MemoryEvidence['stage'], method: MemoryEvidence['method'],
        effect: MemoryEvidence['effect'], observation: string, validity = 'eligible', extra?: MemoryEvidence['references'][number]) {
        group.history.push({
          id: record.recordingId + ':' + key, occasion_id: record.recordingId, observed_at: observedAt,
          stage, method, effect, validity, observation, references: extra ? [root, extra] : [root],
          state_after: 'insufficient_evidence', retention_after: 'unverified',
        });
      }
      add('recording', source.recorded_at, 'answer', 'rule_observation', 'neutral', '原始录音保存在本机。');
      reviews.forEach((review, index) => {
        const observation = observations[index].find(item => item.kind === baseline.kind);
        if (!observation) return;
        const recognition = chosen && record.probe?.answer === 'recognition' && baseline.kind !== 'audio_pause';
        const eligible = (!review.partial || baseline.kind === 'audio_pause') && !recognition;
        const effect = observation.status === 'candidate' && eligible ? 'supports' :
          observation.status === 'observed' && !review.partial && earlier ? 'contradicts' : 'neutral';
        const details = recognition ? '学习者指出可能有识别错误，这一观察不能确认表达问题。' :
          review.partial && baseline.kind !== 'audio_pause' ? '核对稿仍有未识别片段，保留本次观察并等待补充。' : observation.detail;
        const range = observation.range ? { ...root, start_seconds: observation.range.start,
          end_seconds: observation.range.end } : undefined;
        add('review-' + index, review.reviewedAt, 'diagnosis', 'rule_observation', effect, details,
          index === reviews.length - 1 ? 'eligible' : 'superseded', range);
      });
      if (chosen && record.probe) {
        const probe = {
          expression: '学习者回听后确认这是原话，原因仍可进一步核对。',
          recognition: '学习者指出识别可能遗漏或改写了原话。',
          unsure: '学习者回听后仍无法确定。',
        }[record.probe.answer];
        add('probe', latest.reviewedAt, 'followup', 'self_report',
          record.probe.answer === 'recognition' && baseline.kind !== 'audio_pause' ? 'contradicts' : 'neutral', probe);
      }
      const usableBaseline = !latest.partial && record.probe?.answer !== 'recognition' && baseline.status === 'candidate';
      if (chosen && record.plan && record.rehearsal) {
        const take = record.rehearsal;
        const check = signalsFor(record.prompt, take.transcript).find(item => item.kind === baseline.kind);
        const improved = usableBaseline && !!take.transcript.review && !take.transcript.review.partial && check?.status === 'observed';
        add('practice', take.transcript.review?.reviewedAt ?? take.recordedAt, 'practice', 'rule_observation',
          improved ? 'improved' : 'neutral', improved ? '重新口述后出现了此前缺少的表达线索。' : '已重新口述，变化尚待核对。',
          'eligible', { kind: 'local_rehearsal', id: take.id, item_id: record.prompt.id, content_version: record.promptVersion });
      }
      const transfer = record.transfer?.take;
      if (chosen && transfer && record.transfer) {
        const prompt = record.transfer.prompt;
        const check = signalsFor(prompt, transfer.transcript).find(item => item.kind === baseline.kind);
        const visible = !!transfer.transcript.review && !transfer.transcript.review.partial && check?.status === 'observed';
        add('transfer', transfer.transcript.review?.reviewedAt ?? transfer.recordedAt, 'transfer', 'rule_observation',
          'neutral', visible ? '在新主题上找到对应表达线索，独立迁移仍待核查。' : '已在新主题独立录音，表达表现尚待核查。',
          'eligible', { kind: 'local_transfer', id: transfer.id, item_id: prompt.id, content_version: record.version });
      }
    }
  }
  return Array.from(groups.values(), projectSpeakingGroup).sort((left, right) => left.id.localeCompare(right.id));
}

function projectSpeakingGroup(group: ErrorMemory): ErrorMemory {
  const unique = new Map(group.history.map(item => [item.id, item]));
  const stageOrder: MemoryEvidence['stage'][] = ['answer', 'diagnosis', 'followup', 'practice', 'transfer'];
  const history = Array.from(unique.values()).sort((left, right) =>
    (left.observed_at ?? '').localeCompare(right.observed_at ?? '') ||
    stageOrder.indexOf(left.stage) - stageOrder.indexOf(right.stage) || left.id.localeCompare(right.id));
  const dates = new Map<string, string>();
  const supported = new Map<string, string>();
  let improved = false;
  let state: MemoryState = 'insufficient_evidence';
  for (const event of history) {
    if (event.stage === 'answer' && event.observed_at) dates.set(event.occasion_id, event.observed_at);
    if (event.validity === 'eligible') {
      if (event.effect === 'supports') {
        supported.set(event.occasion_id, event.references[0].item_id ?? event.occasion_id);
        improved = false;
      } else if (event.effect === 'contradicts') supported.delete(event.occasion_id);
      else if (event.effect === 'improved') improved = true;
      state = improved ? 'improvement_observed' : supported.size ? 'candidate_weakness' : 'insufficient_evidence';
      if (!improved && new Set(supported.values()).size >= 2) state = 'supported_weakness';
    }
    event.state_after = state;
  }
  const seen = [...dates.values()].sort();
  return { ...group, history, state, first_seen: seen[0] ?? null, last_seen: seen[seen.length - 1] ?? null,
    occurrence_count: seen.length, independent_support_count: new Set(supported.values()).size };
}

export function reasonDevelopmentHypothesis(memory: ErrorMemory[]): CrossSkillHypothesis | null {
  const related = memory.filter(row => (row.skill === 'speaking' || row.skill === 'writing') &&
    row.competency === 'reason_development' && (row.state === 'candidate_weakness' || row.state === 'supported_weakness'));
  if (new Set(related.map(item => item.skill)).size !== 2) return null;
  return { id: 'reason_development', label: '写作与口语可能都需要展开理由', memory_ids: related.map(item => item.id),
    next_step: '分别用新写作题和新口语题核对「立场、理由、具体例子」的关系。' };
}
