import { apiRequest } from './client';
import type { LocalTransferSignal } from './reviews';
import type { SpeakingState, StudyCandidate, StudyPlan, StudySkill } from './studyAgent';

export type DailyPreferences = {
  daily_minutes: number;
  preferred_skills: StudySkill[];
  utc_offset_minutes: number;
  allow_model: boolean;
};
export type DailySlot = { candidate: StudyCandidate; estimated_minutes: number; split: boolean };
export type DailyTask = {
  id: string;
  status: 'assigning' | 'active' | 'paused' | 'completed' | 'skipped' | 'blocked';
  candidate: StudyCandidate;
  actual_seconds: number;
  total_seconds: number;
  result: { outcome: string; summary: string } | null;
};
export type DailyPlan = {
  plan_id: number;
  day: string;
  reason: string;
  preferences: DailyPreferences;
  budget_minutes: number;
  actual_seconds: number;
  remaining_seconds: number;
  slots: DailySlot[];
  completed: DailyTask[];
  active: (DailyTask & { decision: StudyPlan | null }) | null;
  reviews: { id: string; skill: StudySkill; target: string; scheduled_for: string; due: boolean; available: boolean }[];
  focus: { skill: StudySkill; label: string; next_step: string }[];
  week_start: string;
  week_end: string;
  stage_goal: string;
  exam_date: string | null;
  target_overall_band: number | null;
  history: { id: number; day: string; reason: string; slots: DailySlot[]; actual_seconds: number; completed_titles: string[] }[];
};
export type TaskIntent =
  | { action: 'start'; plan_id: number }
  | { action: 'skip'; plan_id: number; candidate_id: string }
  | { action: 'skip' | 'pause' | 'pulse' | 'resume'; task_id: string; foreground?: boolean };
export type LocalPlanSignals = { speaking: SpeakingState[]; review_signals: LocalTransferSignal[] };

export function refreshDaily(learner: string, signals: LocalPlanSignals, preferences?: DailyPreferences) {
  return apiRequest<DailyPlan>('/api/v1/study-plan/replan?learner_id=' + encodeURIComponent(learner), {
    method: 'POST', body: JSON.stringify({
      ...signals, client_offset_minutes: -new Date().getTimezoneOffset(), ...(preferences && { preferences }),
    }),
  });
}
export function updateDailyTask(learner: string, intent: TaskIntent, signals: LocalPlanSignals) {
  return apiRequest<DailyPlan>('/api/v1/study-plan/task?learner_id=' + encodeURIComponent(learner), {
    method: 'POST', body: JSON.stringify({ ...intent, ...signals }),
  }, 60_000);
}
