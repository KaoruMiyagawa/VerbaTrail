import { apiRequest } from './client';

export interface WritingChart {
  kind: 'line' | 'bar' | 'table';
  title: string;
  unit: string;
  categories: string[];
  series: { label: string; values: number[] }[];
}

export interface ChartCheck {
  status: 'supported' | 'conflicting' | 'unclear';
  observation: string;
  explanation: string;
  quote: string | null;
}

export type ChartComparison = 'improvement_observed' | 'observed_on_new_chart' | 'conflicting' | 'insufficient_evidence';

export function listAcademicCharts(signal?: AbortSignal) {
  return apiRequest<{ task_id: string; version: string; title: string; kind: WritingChart['kind'] }[]>(
    '/api/v1/writing/academic-task-1', { signal });
}
