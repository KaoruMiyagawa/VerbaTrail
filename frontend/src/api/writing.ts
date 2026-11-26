import { apiRequest } from './client.ts';

export interface WritingTask {
  version: string;
  title: string;
  prompt: string;
  instruction: string;
  suggested_words: number;
  max_characters: number;
  checklist: string[];
}

export interface WritingTaskCard {
  task_id: string;
  version: string;
  title: string;
  theme: string;
  question_type: 'discussion' | 'opinion' | 'advantages_disadvantages' | 'problem_solution' | 'two_part';
  status: 'not_started' | 'draft' | 'submitted';
}

export interface WritingDraft {
  body: string;
  version: number;
  updated_at: string;
}

export interface WritingFeedback {
  method: 'deterministic_text_metrics';
  rule_version: string;
  confidence: 'observable_text_only';
  semantic_quality: 'not_assessed';
  word_count: number;
  below_suggested_words: boolean;
  paragraph_blocks: number;
  word_count_change: number | null;
}

export interface WritingRevisionSummary {
  id: string;
  number: number;
  source_revision_id: string | null;
  submitted_at: string;
  feedback: WritingFeedback;
}

export interface WritingRevision extends WritingRevisionSummary {
  body: string;
}

export interface WritingSession {
  session_id: string;
  task: WritingTask;
  draft: WritingDraft;
  revisions: WritingRevisionSummary[];
}

type DraftInput = Pick<WritingDraft, 'body' | 'version'>;
export type WritingSubmission = DraftInput & { idempotency_key: string };
const ROOT = '/api/v1/writing';
const BASE = ROOT + '/sessions';
const LEARNER = 'default_learner';
const query = new URLSearchParams({ learner_id: LEARNER });

export function listWritingTasks(signal?: AbortSignal) {
  return apiRequest<WritingTaskCard[]>(`${ROOT}/tasks?${query}`, { signal });
}

export function openWriting(signal?: AbortSignal, taskId?: string) {
  return apiRequest<WritingSession>(BASE, {
    method: 'POST', body: JSON.stringify({ learner_id: LEARNER, task_id: taskId }), signal,
  });
}

export function getWritingSession(session: string) {
  return apiRequest<WritingSession>(`${BASE}/${encodeURIComponent(session)}?${query}`);
}

export function saveWritingDraft(session: string, input: DraftInput & { advance_version?: boolean }) {
  return apiRequest<WritingDraft>(`${BASE}/${encodeURIComponent(session)}/draft?${query}`, {
    method: 'PUT', body: JSON.stringify(input),
  });
}

export function submitWriting(session: string, input: WritingSubmission) {
  return apiRequest<WritingRevision>(`${BASE}/${encodeURIComponent(session)}/revisions?${query}`, {
    method: 'POST', body: JSON.stringify(input),
  });
}

export function getWritingRevision(session: string, revision: string) {
  return apiRequest<WritingRevision>(`${BASE}/${encodeURIComponent(session)}/revisions/${encodeURIComponent(revision)}?${query}`);
}
