import { apiRequest } from './client';

export type ListeningKind = 'single_choice' | 'multi_select' | 'table_fill' | 'sentence_fill' | 'matching';
export type ListeningCategory = 'daily_life' | 'phone_booking' | 'campus_discussion' | 'public_venue' | 'academic_lecture';
export type ListeningAnswer = string | string[];
export type ListeningAnswers = Record<string, ListeningAnswer>;

export interface ListeningQuestion {
  id: string;
  prompt: string;
  options: string[];
  number: number;
  kind: ListeningKind;
  select_count?: number;
  max_words?: number;
  table_row?: [subject: string, field: string];
  correct_answer?: ListeningAnswer;
  explanation?: string;
  start_seconds?: number;
  end_seconds?: number;
}

interface ListeningMaterial {
  id: string;
  category: ListeningCategory;
  title: string;
  scenario: string;
  duration_seconds: number;
  content_version: string;
}

export interface ListeningCard extends ListeningMaterial {
  question_count: number;
  question_types: ListeningKind[];
  active_session_id: string | null;
  latest_completed_session_id: string | null;
  latest_score: number | null;
  completed_count: number;
}

export interface ListeningLesson extends ListeningMaterial {
  audio_url: string;
  audio_version: string;
  evaluation_rule_version: string;
  evaluation_source: 'rule_check';
  audio_source: string;
  rights: string;
  questions: ListeningQuestion[];
}

export interface ListeningResult {
  question: ListeningQuestion;
  submitted_answer: ListeningAnswer;
  is_correct: boolean;
  tutorial_available: boolean;
  tutorial_unavailable_reason: 'word_limit' | 'unresolved_fill' | null;
}

export interface ListeningSession {
  session_id: string;
  status: string;
  lesson: ListeningLesson;
  answers: ListeningAnswers;
  score?: number;
  results?: ListeningResult[];
  assessment_note?: string;
}

export interface ListeningHistory {
  session_id: string;
  lesson_id: string;
  title: string;
  content_version: string;
  question_count: number;
  started_at: string;
  completed_at: string | null;
  status: string;
  score: number | null;
}

const BASE = '/api/v1/listening';
const sessionPath = (id: string) => `${BASE}/sessions/${encodeURIComponent(id)}`;
export const listListeningLessons = (signal?: AbortSignal) => apiRequest<ListeningCard[]>(`${BASE}/lessons`, { signal });
export const getListeningHistory = (signal?: AbortSignal) => apiRequest<ListeningHistory[]>(`${BASE}/history`, { signal });
export const getListeningSession = (id: string, signal?: AbortSignal) => apiRequest<ListeningSession>(sessionPath(id), { signal });
export const startListeningSession = (lesson: ListeningMaterial) =>
  apiRequest<ListeningSession>(`${BASE}/sessions`, {
    method: 'POST',
    body: JSON.stringify({ lesson_id: lesson.id, content_version: lesson.content_version }),
  });
export const submitListeningSession = (id: string, answers: ListeningAnswers) =>
  apiRequest<ListeningSession>(`${sessionPath(id)}/submit`, {
    method: 'POST', body: JSON.stringify({ answers, idempotency_key: `listen-${id}` }),
  });
