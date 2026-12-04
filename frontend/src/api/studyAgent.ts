import { apiRequest } from './client';
import type { LocalTransferSignal } from './reviews';
import type { WorkspaceId } from '../app-shell/navigation';

export type StudySkill = 'reading' | 'listening' | 'writing' | 'speaking';
export type SpeakingStage = 'review' | 'diagnose' | 'practice' | 'transfer' | 'finished' | 'missing' | 'unavailable';
export type SpeakingState = { recording_id: string; stage: SpeakingStage };
export type StudyCandidate = {
  id: string; skill: StudySkill; action: 'collect_evidence' | 'diagnose' | 'practice' | 'transfer' | 'review';
  title: string; reason: string; minutes: number; target: string | null; evidence: string[];
  evidence_notes: Record<string, string>;
  goal_reason?: string | null;
  source?: { format?: string };
};
export type StudyResult = {
  outcome: string; reference?: string; summary: string;
  teaching?: { observation: string; explanation?: string | null; quote?: string | null };
};
export type StudyExecution = { workspace: WorkspaceId } & Record<string, string | undefined>;
export type StudyPlan = {
  id: string; state: 'planning' | 'recommended' | 'starting' | 'running' | 'completed' | 'blocked' | 'skipped' | 'superseded' | 'empty';
  minutes: number; allow_model: boolean; mode: 'rules' | 'model'; reason: string;
  candidates: StudyCandidate[]; selected_id: string | null; action_id: string | null;
  execution: StudyExecution | null;
  result: StudyResult | null;
  model_audit: { fallback?: string; daily_limit?: number; reported_tokens?: number; criterion?: string };
  charged_tokens: number;
};
const PATH = '/api/v1/study-agent/decisions';
const scope = (learner: string) => '?learner_id=' + encodeURIComponent(learner);
export const studyHistory = (learner: string) => apiRequest<StudyPlan[]>(PATH + scope(learner));
export const decideStudy = (learner: string, payload: {
  request_key: string; minutes: number; allow_model: boolean; speaking: SpeakingState[]; review_signals: LocalTransferSignal[];
}) => apiRequest<StudyPlan>(PATH + scope(learner), { method: 'POST', body: JSON.stringify(payload) }, 60_000);
function act(learner: string, id: string, action: string, payload?: object) {
  return apiRequest<StudyPlan>(PATH + '/' + encodeURIComponent(id) + '/' + action + scope(learner), {
    method: 'POST', ...(payload && { body: JSON.stringify(payload) }),
  });
}
export const startStudy = (learner: string, id: string, candidate_id: string, speaking: SpeakingState[]) =>
  act(learner, id, 'start', { candidate_id, speaking });
export const syncStudy = (learner: string, id: string, speaking: SpeakingState[]) =>
  act(learner, id, 'sync', { speaking });
export const skipStudy = (learner: string, id: string) => act(learner, id, 'skip');
