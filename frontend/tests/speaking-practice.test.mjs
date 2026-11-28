import assert from 'node:assert/strict';
import { test } from 'node:test';
import { advanceSpeakingRun, planSpeakingRun, preparationRemaining } from '../src/learn/speakingPractice.ts';
import { assignSpeakingTransfer, observeSpeech, skillForPrompt } from '../src/learn/speakingTutorModel.ts';

const one = { id: 'old', part: 1, topic: 'study', version: 'speaking-part1-v1' };
const two = { id: 'new', part: 1, topic: 'study', version: 'speaking-s2-v1' };
const card = { id: 'card', part: 2, topic: 'study', version: 'speaking-s2-v1' };
const discussion = { id: 'discussion', card_id: card.id, part: 3, topic: 'study', version: 'speaking-s2-v1' };
const next = { ...discussion, id: 'next' };
const unrelated = { ...discussion, id: 'other', version: 'future-version' };
const catalogue = [one, two, card, discussion, next, unrelated];

test('constructs distinct modes and only follows the selected card and content version', () => {
  assert.deepEqual(planSpeakingRun(catalogue, 'free', discussion), [discussion]);
  assert.deepEqual(planSpeakingRun(catalogue, 'part1', two), [two, one]);
  assert.deepEqual(planSpeakingRun(catalogue, 'part2', card), [card]);
  assert.deepEqual(planSpeakingRun(catalogue, 'part3', next), [next, discussion]);
  assert.deepEqual(planSpeakingRun(catalogue, 'mock', card), [one, two, card, discussion, next]);
  assert.deepEqual(planSpeakingRun(catalogue, 'mock', two), []);
  assert.deepEqual(planSpeakingRun(catalogue, 'part3', unrelated), []);
});

test('a saved deadline survives reload and a sequence only advances from a recorded question', () => {
  assert.equal(preparationRemaining(70_000, 30_001), 40);
  assert.equal(preparationRemaining(70_000, 69_999), 1);
  assert.equal(preparationRemaining(70_000, 75_000), 0);
  const start = { steps: [{ prompt: one }, { prompt: card }], cursor: 0 };
  assert.equal(advanceSpeakingRun(start, 'clock'), start);
  const previous = { ...start, steps: [{ prompt: one, recordingId: 'audio1' }, { prompt: card, prepEndsAt: 70_000 }] };
  const openCard = advanceSpeakingRun(previous, 'clock');
  assert.equal(openCard.cursor, 1);
  assert.equal(openCard.steps[0].recordingId, 'audio1');
  assert.equal(openCard.steps[1].prepEndsAt, 70_000);
  const done = advanceSpeakingRun({ ...openCard, steps: [previous.steps[0], { ...previous.steps[1], recordingId: 'audio2' }] }, 'clock2');
  assert.equal(done.completedAt, 'clock2');
  assert.equal(done.steps[1].recordingId, 'audio2');
});

test('long turns locate covered cue words while discussion checks the required reasoning move', () => {
  const observed = (prompt, text) => observeSpeech(prompt, { review: { text } }).find(item => item.skill === 'detail');
  const long = {
    ...card, kind: 'long_turn', text: 'Describe a skill',
    cues: [{ text: 'What kind', signals: ['paper folding'] }, { text: 'How it ended', signals: ['finished'] }],
  };
  const debate = { ...discussion, kind: 'discussion', text: 'Compare the options', discussionFocus: 'compare' };
  assert.match(observed(long, 'I learned paper folding. Then I finished a small boat.').detail, /2\/2/);
  assert.equal(observed(long, 'I learned about wallpaper folding.').status, 'candidate');
  assert.equal(observed(debate, 'I think both ideas are helpful.').status, 'candidate');
  assert.equal(observed(debate, 'I prefer the first option, whereas my neighbours want the second.').status, 'observed');
  assert.match(skillForPrompt(long, 'detail').training, /主题卡/);
  assert.match(skillForPrompt(debate, 'detail').training, /对比/);
  const longTransfer = assignSpeakingTransfer('detail', [], long);
  assert.equal(longTransfer.part, 2);
  assert.equal(longTransfer.cues.length, 4);
  assert.notEqual(longTransfer.topic, long.topic);
  const debateTransfer = assignSpeakingTransfer('detail', [longTransfer.id], debate);
  assert.equal(debateTransfer.part, 3);
  assert.equal(debateTransfer.discussionFocus, debate.discussionFocus);
  assert.notEqual(debateTransfer.topic, debate.topic);
});

test('each part has enough unused cross-topic transfer prompts for a complete catalogue pass', () => {
  for (const [part, count] of [[1, 15], [2, 6], [3, 18]]) {
    const used = [];
    for (let index = 0; index < count; index++) {
      const assigned = assignSpeakingTransfer('detail', used, {
        id: 'baseline', part, topic: 'community', discussionFocus: 'proposal',
      });
      assert.ok(assigned);
      assert.notEqual(assigned.topic, 'community');
      assert.ok(!used.includes(assigned.id));
      used.push(assigned.id);
    }
  }
});
