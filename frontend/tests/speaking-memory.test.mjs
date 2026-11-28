import assert from 'node:assert/strict';
import { test } from 'node:test';
import { reasonDevelopmentHypothesis, speakingMemory } from '../src/profile-workspace/speakingMemory.ts';

const recording = (id, promptId, learner = 'student', part = 1) => {
  const originalAnswer = 'I like walking because I enjoy green spaces and the streets feel calm.';
  const review = { text: originalAnswer, source: 'manual', partial: false, reviewedAt: `2026-11-${id}T08:00:00Z` };
  return {
    learnerId: learner, recordingId: id, version: 'speaking-tutor-s1-v1', revision: 1,
    promptVersion: 'original-v1', prompt: { id: promptId, part, kind: 'enjoy', text: 'What do you enjoy?' },
    initial: { review }, probe: { skill: 'detail', answer: 'expression' },
  };
};
const metadata = record => ({
  recording_id: record.recordingId, learner_id: record.learnerId,
  prompt_id: record.prompt.id, prompt_version: record.promptVersion,
  recorded_at: `2026-11-${record.recordingId}T07:59:00Z`,
});
const reason = rows => rows.find(row => row.competency === 'reason_development');

test('Speaking evidence is local, version-linked, learner-specific and deduplicated', () => {
  const one = recording('01', 'local-a');
  const two = recording('02', 'local-b');
  const foreign = recording('03', 'local-c', 'other');
  const stale = { ...recording('04', 'local-d'), promptVersion: 'earlier' };
  const result = speakingMemory('student', [one, one, two, foreign, stale],
    [metadata(one), metadata(two), metadata(foreign), { ...metadata(stale), prompt_version: 'newer' }]);
  const row = reason(result);
  assert.equal(row.occurrence_count, 2);
  assert.equal(row.independent_support_count, 2);
  assert.equal(row.state, 'supported_weakness');
  assert.equal(row.retention, 'unverified');
  assert.ok(row.history.some(event => event.method === 'self_report'));
  assert.doesNotMatch(JSON.stringify(result), /I like walking|transcript|"quote"/);
});

test('A new checked transcript can remove support without erasing earlier observations', () => {
  const record = recording('01', 'local-a');
  record.earlierReviews = [record.initial.review];
  record.initial.review = { ...record.initial.review, reviewedAt: '2026-11-01T09:00:00Z',
    text: 'I like walking because it is quiet. For example, last week I found a small garden.' };
  const row = reason(speakingMemory('student', [record], [metadata(record)]));
  assert.equal(row.occurrence_count, 1);
  assert.equal(row.state, 'insufficient_evidence');
  assert.ok(row.history.some(event => event.validity === 'superseded' && event.effect === 'supports'));
  assert.ok(row.history.some(event => event.effect === 'contradicts'));
  assert.ok(!JSON.stringify(row).includes('small garden'));
  record.initial.review = { ...record.earlierReviews[0] };
  record.probe.answer = 'recognition';
  const corrected = reason(speakingMemory('student', [record], [metadata(record)]));
  assert.equal(corrected.independent_support_count, 0);
  assert.equal(corrected.state, 'insufficient_evidence');
});

test('Speaking rehearsal and fresh transfer retain their distinct references and evidence limits', () => {
  const record = recording('01', 'local-a');
  const response = { review: { ...record.initial.review, text: 'For example, last week I walked for twenty minutes.',
    reviewedAt: '2026-11-02T08:00:00Z' } };
  record.plan = 'detail';
  record.rehearsal = { id: 'local-practice', recordedAt: '2026-11-02T07:59:00Z', transcript: response };
  record.transfer = { prompt: { ...record.prompt, id: 'different-topic' }, take: { id: 'local-transfer',
    recordedAt: '2026-11-03T07:59:00Z', transcript: { review: { ...response.review, reviewedAt: '2026-11-03T08:00:00Z' } } } };
  const practiced = reason(speakingMemory('student', [record], [metadata(record)]));
  assert.equal(practiced.state, 'improvement_observed');
  assert.equal(practiced.retention, 'unverified');
  assert.equal(practiced.occurrence_count, 1);
  assert.equal(practiced.history.find(event => event.stage === 'transfer').references[1].id, 'local-transfer');
  assert.ok(practiced.history.every(event => event.effect !== 'transfer_passed'));
  assert.equal(reasonDevelopmentHypothesis([practiced]), null);
  const before = reason(speakingMemory('student', [{ ...record, plan: undefined }], [metadata(record)]));
  const writing = { ...before, id: 'writing:reason-development', skill: 'writing' };
  assert.deepEqual(reasonDevelopmentHypothesis([writing, before]).memory_ids, [writing.id, before.id]);
  assert.equal(reasonDevelopmentHypothesis([writing]), null);
});

test('Speaking distinguishes audio pauses from word repetitions and ignores partial text as support', () => {
  const record = recording('01', 'local-a');
  record.initial.review = { ...record.initial.review, text: 'I like like walking around the streets.', partial: true };
  record.initial.original = { speechDetected: true, pauses: [{ start: 4, end: 6 }], segments: [] };
  record.probe = { skill: 'delivery', answer: 'recognition' };
  const rows = speakingMemory('student', [record], [metadata(record)]);
  assert.equal(rows.find(row => row.cause === 'audio_pause').state, 'candidate_weakness');
  assert.equal(rows.find(row => row.cause === 'word_repetition').state, 'insufficient_evidence');
  assert.ok(rows.find(row => row.cause === 'audio_pause').history.some(event =>
    event.references.some(ref => ref.start_seconds === 4 && ref.end_seconds === 6)));
});
