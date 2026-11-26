import assert from 'node:assert/strict';
import test from 'node:test';
import { compareWriting, countWritingWords } from '../src/learn/writingText.ts';
import { getWritingSession, listWritingTasks, openWriting } from '../src/api/writing.ts';

test('free writing lists tasks and reads the exact selected session without reopening the default', async (t) => {
  const requests = [];
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    requests.push({ url: new URL(url), method: init.method, body: init.body && JSON.parse(init.body) });
    return Response.json({});
  });

  await listWritingTasks();
  await openWriting(undefined, 'ai-in-education');
  await getWritingSession('session/selected');
  await openWriting();

  assert.deepEqual(requests.map(call => [call.url.pathname, call.method, call.body]), [
    ['/api/v1/writing/tasks', undefined, undefined],
    ['/api/v1/writing/sessions', 'POST', { learner_id: 'default_learner', task_id: 'ai-in-education' }],
    ['/api/v1/writing/sessions/session%2Fselected', undefined, undefined],
    ['/api/v1/writing/sessions', 'POST', { learner_id: 'default_learner' }],
  ]);
  assert.equal(requests[2].url.searchParams.get('learner_id'), 'default_learner');
});

test('word count treats contractions and hyphenated terms as one word', () => {
  assert.equal(countWritingWords('  Café\nI don’t use one-size-fits-all methods. 📝'), 6);
  assert.equal(countWritingWords('📝 \n —  _'), 0);
});

test('revision comparison preserves order and literal markup and bounds long comparisons', () => {
  assert.deepEqual(compareWriting('A\nB\nC', 'A\n<script>\nC'), [
    { kind: 'same', text: 'A' },
    { kind: 'removed', text: 'B' },
    { kind: 'added', text: '<script>' },
    { kind: 'same', text: 'C' },
  ]);
  assert.equal(compareWriting('a\n'.repeat(600), 'b\n'.repeat(600)), null);
});
