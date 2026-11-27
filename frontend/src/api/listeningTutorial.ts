import { apiRequest } from './client';

export type ListeningTutorialStage = 'probe' | 'practice' | 'transfer';

export interface ListeningTutorialItem {
  id: string;
  scenario: string;
  question: string;
  options: string[];
  audio_url: string;
  feedback?: {
    selected_index: number;
    correct_index: number;
    is_correct: boolean;
    transcript: string;
    explanation: string;
  };
}

export interface ListeningTutorialState {
  source_attempt_id: string;
  content_version: string;
  source: {
    prompt: string;
    selected_answer: string;
    correct_answer: string;
    audio_url: string;
    start_seconds: number;
    end_seconds: number;
    explanation: string;
  };
  hypotheses: { id: string; text: string; status: 'self_reported' | 'unresolved' }[];
  probe: { question: string; answer: string | null; choices: { id: string; label: string }[] };
  practice_skill: string | null;
  practice: ListeningTutorialItem | null;
  transfer: ListeningTutorialItem | null;
  transfer_unavailable: boolean;
  ability_status: 'not_assessed';
}

function path(session: string, question: string) {
  return `/api/v1/listening/sessions/${encodeURIComponent(session)}/tutorial/${encodeURIComponent(question)}`;
}

export function startListeningTutorial(session: string, question: string, signal?: AbortSignal) {
  return apiRequest<ListeningTutorialState>(`${path(session, question)}/start`, { method: 'POST', signal });
}

export function readListeningTutorial(session: string, question: string) {
  return apiRequest<ListeningTutorialState | null>(path(session, question));
}

export function answerListeningTutorial(session: string, question: string, stage: ListeningTutorialStage, selection: number | string) {
  return apiRequest<ListeningTutorialState>(`${path(session, question)}/answer`, {
    method: 'PUT', body: JSON.stringify({ stage, selection }),
  });
}
