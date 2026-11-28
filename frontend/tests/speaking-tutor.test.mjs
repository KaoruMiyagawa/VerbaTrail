import assert from 'node:assert/strict';
import { test } from 'node:test';
import { assignSpeakingTransfer, observeSpeech } from '../src/learn/speakingTutorModel.ts';

const prompt = { id: 'daily-routine', kind: 'enjoy', text: 'What part of your daily routine do you enjoy most, and why?' };
const reviewed = (text, partial = false) => ({ text, partial, source: 'reviewed_model', reviewedAt: '2026-11-28T00:00:00Z' });
const observations = (record, question = prompt) =>
  Object.fromEntries(observeSpeech(question, record).map(item => [item.skill, item]));

test('unreviewed recognition stays separate from evidence about expression', () => {
  const original = {
    segments: [{ start: 1, end: 4, text: 'I am agree that that it is good.', confidence: 'low' }],
    pauses: [], speechDetected: true,
  };
  const before = observations({ original });
  assert.equal(before.language.status, 'insufficient');
  assert.equal(before.delivery.quote, undefined);
  const afterCorrection = observations({ original, review: reviewed('I agree that it is good.') });
  assert.equal(afterCorrection.language.status, 'insufficient');
  assert.equal(afterCorrection.delivery.quote, undefined);
  const verified = observations({ original, review: reviewed('I am agree that it is good.') });
  assert.equal(verified.language.status, 'candidate');
  assert.match(verified.language.quote, /I am agree/);
  assert.equal(original.segments[0].confidence, 'low');
});

test('five dimensions quote concrete cues and distinguish checked repetitions from measured gaps', () => {
  const raw = { pauses: [{ start: 3, end: 4.2 }], speechDetected: true };
  const result = observations({
    original: raw,
    review: reviewed('I love making tea. For example, last week I I made mint tea after work.'),
  });
  assert.equal(result.direct.status, 'observed');
  assert.equal(result.detail.status, 'observed');
  assert.match(result.detail.quote, /last week/);
  assert.equal(result.organization.status, 'observed');
  assert.equal(result.delivery.status, 'candidate');
  assert.deepEqual(result.delivery.range, raw.pauses[0]);
  assert.match(result.delivery.quote, /I I/);
});

test('the transfer question changes topic and its evidence uses the same selected skill', () => {
  const initial = observations({ review: reviewed('I like making tea because it helps me relax.') });
  assert.equal(initial.detail.status, 'candidate');
  const first = assignSpeakingTransfer('detail', []);
  assert.notEqual(first.id, prompt.id);
  assert.match(first.text, /work in practice/);
  const second = assignSpeakingTransfer('detail', [first.id]);
  assert.notEqual(first.id, second.id);
  const later = observations({
    review: reviewed('I would suggest a seed swap. For example, last week we met at the library.'),
  }, first);
  assert.equal(later.detail.status, 'observed');
  assert.equal(later.delivery.status, 'insufficient');
  assert.equal(assignSpeakingTransfer('detail', ['neighborhood-event', 'travel-day', 'local-exhibition',
    'outdoor-space', 'food-waste', 'museum-visit']), undefined);
});
