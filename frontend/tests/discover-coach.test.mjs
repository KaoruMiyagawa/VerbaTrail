import assert from 'node:assert/strict';
import test from 'node:test';
import { findReadingSources, parsePublicPapers } from '../src/learn/discoverSources.ts';
import { coachExample, coachInstruction, learnerEvidenceLevel, tutoringFocus } from '../src/learn/ieltsTutor.ts';

test('resource search matches Chinese topics and English terms in published sources', () => {
  assert.ok(findReadingSources('教育').some(source => source.publisher === 'UNESCO'));
  assert.ok(findReadingSources('public transport').some(source => source.publisher === 'UN-Habitat'));
  assert.deepEqual(findReadingSources('physical activity', 'education'), []);
});

test('literature results keep only real DOI identities and deduplicate repeated records', () => {
  const article = { DOI: '10.1234/A', title: ['Public transport and air quality'], published: { 'date-parts': [[2024]] } };
  const { length, 0: paper } = parsePublicPapers({ message: { items: [
    article, { ...article, DOI: '10.1234/a' }, { DOI: 'javascript:alert(1)', title: ['Unsafe'] }, {},
  ] } });
  assert.equal(length, 1);
  assert.equal(paper.url, 'https://doi.org/10.1234/A');
  assert.equal(paper.year, 2024);
});

test('tutoring distinguishes invalidated work and chooses repeated eligible evidence over a candidate', () => {
  const assessment = { evidence_type: 'initial_assessment', evidence_validity: 'eligible' };
  assert.equal(learnerEvidenceLevel({ evidence: [{ ...assessment, evidence_validity: 'invalidated' }] }), '待了解');
  assert.equal(learnerEvidenceLevel({ evidence: [assessment] }), '有初评证据');
  const row = (id, state, validity, independent_support_count) => ({
    id, state, independent_support_count, next_step: '用新题核对', history: [{ validity }],
  });
  assert.equal(tutoringFocus([
    row('invalid', 'supported_weakness', 'invalidated', 9),
    row('uncertain', 'candidate_weakness', 'eligible', 4),
    row('repeat', 'supported_weakness', 'eligible', 2),
  ]).id, 'repeat');
  assert.match(coachInstruction('writing', 'practice'), /理由/);
  assert.match(coachInstruction('writing', 'transfer'), /独立/);
  assert.match(coachExample('writing', 'practice').text, /For example/);
  assert.equal(coachExample('writing', 'transfer'), undefined);
});
