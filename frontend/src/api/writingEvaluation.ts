import { apiRequest } from './client';

export type EvaluationStage = 'revision' | 'transfer';
type Verdict = 'improved' | 'partial' | 'not_observed' | 'insufficient_evidence';

export interface WritingEvaluation {
  state: 'not_assessed' | 'processing' | 'candidate';
  reason: string | null;
  can_request: boolean;
  result: {
    verdict: Verdict;
    findings: {
      kind: 'target' | 'surface_only' | 'remaining_issue' | 'new_issue' | 'uncertainty';
      explanation: string;
      citations: { source: 'original' | 'revision' | 'transfer'; quote: string }[];
    }[];
    next_step: string;
  } | null;
}

const path = (run: string, learner: string, stage: EvaluationStage) =>
  `/api/v1/assessment-runs/${encodeURIComponent(run)}/writing/evaluations/${stage}?learner_id=${encodeURIComponent(learner)}`;

export const readWritingEvaluation = (run: string, learner: string, stage: EvaluationStage, signal?: AbortSignal) =>
  apiRequest<WritingEvaluation>(path(run, learner, stage), { signal });

export const requestWritingEvaluation = (run: string, learner: string, stage: EvaluationStage) =>
  apiRequest<WritingEvaluation>(path(run, learner, stage), {
    method: 'POST', body: JSON.stringify({ allow_model: true }),
  }, 45_000);
