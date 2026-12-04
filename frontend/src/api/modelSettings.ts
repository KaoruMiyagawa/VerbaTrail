import { apiRequest } from './client';

export type ModelAccessMode = 'managed' | 'byok' | 'offline';

export type ModelSettings = {
  access_mode?: ModelAccessMode;
  managed_gateway_configured?: boolean;
  managed_gateway_model?: string;
  base_url: string;
  model_name: string;
  enabled: boolean;
  has_api_key: boolean;
  token_budget: number;
  per_call_tokens: number;
  recent_calls: { provider: string; model: string; status: string; latency_ms: number; total_tokens: number; failure: string | null }[];
};

export function getModelSettings() { return apiRequest<ModelSettings>('/api/v1/model-settings'); }
export function saveModelSettings(settings: Partial<Omit<ModelSettings, 'has_api_key' | 'recent_calls' | 'managed_gateway_configured' | 'managed_gateway_model'>> & { access_mode?: ModelAccessMode; api_key?: string; clear_api_key?: boolean }) {
  return apiRequest<ModelSettings>('/api/v1/model-settings', { method: 'PUT', body: JSON.stringify(settings) });
}
export function testModelConnection() { return apiRequest<{ ok: boolean; model: string; latency_ms: number; prompt_tokens: number; completion_tokens: number }>('/api/v1/model-settings/test', { method: 'POST' }, 40_000); }
