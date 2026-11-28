import { apiRequest } from './client';

export interface LearnerEvidence {
  evidence_type: string;
  evidence_source: string;
  evidence_reference: string;
  evidence_validity: string;
  evaluation_method: string;
  content_version: string | null;
  observed_at: string;
  observation: string;
}
export interface LearnerSkill {
  skill_id: string;
  assessment_status: 'not_assessed' | 'observed';
  has_learning_record: boolean;
  evidence_levels: string[];
  evidence: LearnerEvidence[];
  limitations: string[];
}
export type MemoryState = 'insufficient_evidence' | 'candidate_weakness' | 'supported_weakness' |
  'improvement_observed' | 'transfer_verified';
export type MemoryRetention = 'unverified' | 'pending_delayed_review' | 'delayed_review_supported';
export type MemoryReference = {
  kind: string;
  id: string;
  content_version?: string | null;
  item_id?: string | null;
  quote?: string | null;
  audio_url?: string | null;
  start_seconds?: number | null;
  end_seconds?: number | null;
};
export type MemoryEvidence = {
  id: string;
  occasion_id: string;
  observed_at: string | null;
  stage: 'answer' | 'diagnosis' | 'followup' | 'practice' | 'revision' | 'transfer' | 'delayed_review';
  method: 'objective_answer' | 'self_report' | 'rule_observation' | 'model_inference';
  effect: 'neutral' | 'supports' | 'contradicts' | 'improved' | 'transfer_passed' |
    'transfer_failed' | 'review_passed' | 'review_failed';
  validity: string;
  observation: string;
  references: MemoryReference[];
  uncertainty?: string | null;
  validity_history?: { id: string; status: string; reason: string; audited_at: string }[];
  state_after: MemoryState;
  retention_after: MemoryRetention;
};
export type ErrorMemory = {
  id: string;
  skill: string;
  competency: string;
  cause: string;
  label: string;
  first_seen: string | null;
  last_seen: string | null;
  occurrence_count: number;
  independent_support_count: number;
  independent_counter_count?: number;
  state: MemoryState;
  retention: MemoryRetention;
  uncertainty: string;
  next_step: string;
  history: MemoryEvidence[];
};
export type CrossSkillHypothesis = {
  id: string;
  label: string;
  memory_ids: string[];
  next_step: string;
};
export interface LearnerModel {
  skills: LearnerSkill[];
  error_memory?: ErrorMemory[];
  cross_skill_hypotheses?: CrossSkillHypothesis[];
}
export function getLearnerModel(learnerId: string, signal: AbortSignal): Promise<LearnerModel> {
  return apiRequest(`/api/v1/learner-model?learner_id=${encodeURIComponent(learnerId)}`, { signal });
}
