import { useEffect, useState } from 'react';
import type { WorkspaceId } from '../app-shell/navigation';
import { getModelSettings, saveModelSettings, testModelConnection, type ModelAccessMode, type ModelSettings } from '../api/modelSettings';

const initial = { base_url: 'https://api.openai.com/v1', model_name: '', enabled: false, token_budget: 4096, per_call_tokens: 1024 };
const localEndpoint = (value: string) => ['localhost', '127.0.0.1', '[::1]'].some(host => value.includes(host));

export function ModelSettings({ onNavigate, standalone = false, mode, onChangeMode }: {
  onNavigate: (workspace: WorkspaceId) => void;
  standalone?: boolean;
  mode?: 'real' | 'demo';
  onChangeMode?: (mode: 'real' | 'demo') => void;
}) {
  const [accessMode, setAccessMode] = useState<ModelAccessMode>('managed');
  const [gatewayReady, setGatewayReady] = useState(false);
  const [gatewayModel, setGatewayModel] = useState('deepseek-chat');
  const [settings, setSettings] = useState(initial);
  const [key, setKey] = useState('');
  const [hasKey, setHasKey] = useState(false);
  const [clearKey, setClearKey] = useState(false);
  const [calls, setCalls] = useState<ModelSettings['recent_calls']>([]);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);

  async function load() {
    const saved = await getModelSettings();
    setAccessMode(saved.access_mode ?? (saved.enabled ? 'byok' : 'managed'));
    setGatewayReady(Boolean(saved.managed_gateway_configured));
    setGatewayModel(saved.managed_gateway_model || 'deepseek-chat');
    setSettings({ base_url: saved.base_url, model_name: saved.model_name, enabled: saved.enabled,
      token_budget: saved.token_budget, per_call_tokens: saved.per_call_tokens });
    setHasKey(saved.has_api_key);
    setCalls(saved.recent_calls);
  }
  useEffect(() => { void load().catch(() => setStatus('暂时无法读取模型设置。')); }, []);

  async function saveMode(nextMode: ModelAccessMode) {
    setBusy(true); setStatus('');
    try {
      const result = await saveModelSettings({ access_mode: nextMode, enabled: nextMode === 'managed' });
      setAccessMode(result.access_mode ?? nextMode);
      setGatewayReady(Boolean(result.managed_gateway_configured));
      setSettings(prev => ({ ...prev, enabled: result.enabled }));
      setCalls(result.recent_calls);
      setStatus(nextMode === 'managed'
        ? (result.managed_gateway_configured ? '已切换为内置智能模式（零配置）。' : '已选择内置智能模式；当前未部署云端网关，将自动使用离线规则。')
        : '已切换为纯离线规则模式。');
    } catch (error) { setStatus(error instanceof Error ? error.message : '模式切换失败。'); }
    finally { setBusy(false); }
  }

  async function saveByok() {
    setBusy(true); setStatus('');
    try {
      const result = await saveModelSettings({ access_mode: 'byok', ...settings, ...(key && { api_key: key }), clear_api_key: clearKey });
      setAccessMode(result.access_mode ?? 'byok');
      setHasKey(result.has_api_key); setKey(''); setClearKey(false); setCalls(result.recent_calls);
      setStatus('自定义模型设置已保存。');
    } catch (error) { setStatus(error instanceof Error ? error.message : '设置保存失败。'); }
    finally { setBusy(false); }
  }
  async function test() {
    setBusy(true); setStatus('正在发送不含学习内容的连接测试…');
    try {
      const result = await testModelConnection();
      setStatus(`连接成功 · ${result.model} · ${result.latency_ms} ms · ${result.prompt_tokens + result.completion_tokens} tokens`);
      await load();
    } catch (error) { setStatus(error instanceof Error ? error.message : '连接测试失败。'); }
    finally { setBusy(false); }
  }

  const canTestManaged = accessMode === 'managed' && gatewayReady;
  const canTestByok = accessMode === 'byok' && (hasKey || localEndpoint(settings.base_url));

  const content = <>
    <p>默认无需配置 API Key：内置智能模式连接云端托管服务，断网或额度用完时自动降级为本地规则教学。</p>
    <div className="focus-actions" role="group" aria-label="智能服务模式">
      <button className={accessMode === 'managed' ? 'focus-button' : 'focus-button-secondary'} type="button" disabled={busy} onClick={() => void saveMode('managed')}>内置智能模式（零配置）</button>
      <button className={accessMode === 'offline' ? 'focus-button' : 'focus-button-secondary'} type="button" disabled={busy} onClick={() => void saveMode('offline')}>纯离线规则</button>
      <button className={accessMode === 'byok' ? 'focus-button' : 'focus-button-secondary'} type="button" disabled={busy} onClick={() => setAccessMode('byok')}>高级：自定义模型</button>
    </div>
    {accessMode === 'managed' && <p>{gatewayReady ? `内置服务已就绪（${gatewayModel}），无需填写任何密钥。` : '当前环境未配置云端托管网关，学习功能将自动使用离线规则运行。'}</p>}
    {canTestManaged && <div className="focus-actions"><button className="focus-button-secondary" type="button" disabled={busy} onClick={() => void test()}>测试内置服务连接</button></div>}
    <details className="focus-disclosure" open={accessMode === 'byok'}>
      <summary>高级：自定义模型 / 本地 Ollama（BYOK）</summary>
      <form className="model-settings-form" onSubmit={event => { event.preventDefault(); void saveByok(); }}>
        <label>API Base URL <input type="url" autoCapitalize="none" spellCheck={false} required value={settings.base_url} onChange={event => setSettings({ ...settings, base_url: event.target.value })} /></label>
        <label>模型名称 <input autoCapitalize="none" spellCheck={false} required value={settings.model_name} onChange={event => setSettings({ ...settings, model_name: event.target.value })} /></label>
        <label>API Key {hasKey && !clearKey && <span>· 已安全保存</span>}
          <input type="password" autoComplete="new-password" value={key} placeholder={hasKey ? '留空以保留已保存密钥' : '输入 API Key'}
            onChange={event => setKey(event.target.value)} /></label>
        {hasKey && <label className="model-settings-check"><input type="checkbox" checked={clearKey} onChange={event => setClearKey(event.target.checked)} />删除已保存密钥</label>}
        <label className="model-settings-check"><input type="checkbox" checked={settings.enabled} onChange={event => setSettings({ ...settings, enabled: event.target.checked })} />允许调用自定义模型</label>
        <div className="model-settings-budget">
          <label>每日 Token 预算 <input type="number" min={0} max={100000} required value={settings.token_budget}
            onChange={event => setSettings({ ...settings, token_budget: Number(event.target.value) })} /></label>
          <label>单次调用上限 <input type="number" min={64} max={8192} required value={settings.per_call_tokens}
            onChange={event => setSettings({ ...settings, per_call_tokens: Number(event.target.value) })} /></label>
        </div>
        <div className="focus-actions"><button className="focus-button" type="submit" disabled={busy}>保存自定义设置</button>
          <button className="focus-button-secondary" type="button" disabled={busy || !canTestByok} onClick={() => void test()}>测试自定义连接</button></div>
      </form>
    </details>
    {status && <p role="status">{status}</p>}
    <details className="focus-disclosure"><summary>最近的模型调用</summary>{calls.length ? <ul>{calls.map((call, index) => <li key={`${call.provider}-${index}`}>
      {call.provider} / {call.model} · {call.status} · {call.latency_ms} ms · {call.total_tokens} tokens{call.failure && ` · ${call.failure}`}
    </li>)}</ul> : <p>暂无模型调用。</p>}</details>
    <details className="focus-disclosure"><summary>W3 与 Agent 联合验收入口</summary>
      <p>启用模型后，可在现有原创写作诊断与修订流程中核对 W3.1 和 W3.2，再回到学习中心运行 A1 任务选择及 A2 计划。页面会保留每次调用的延迟、Token 和失败代码。</p>
      <div className="focus-actions"><button className="focus-button-quiet" onClick={() => onNavigate('writing')}>打开写作诊断与迁移</button>
        <button className="focus-button-quiet" onClick={() => onNavigate('home')}>打开 A1 与 A2 学习中心</button></div>
      {!settings.enabled && <p>当前模型调用已关闭，规则模式可继续使用。配置完成并启用后，可开始联合验收。</p>}
    </details>
  </>;

  return standalone ? <div className="learn-page model-settings-page">
    <header className="focus-page-header"><h1 className="focus-page-title" tabIndex={-1} data-workspace-heading>模型设置</h1></header>
    <section className="focus-card focus-card-quiet model-settings-card" aria-label="模型配置">{content}</section>
    {onChangeMode && <section className="mobile-mode-settings" aria-labelledby="mobile-mode-title">
      <h2 id="mobile-mode-title">数据模式</h2>
      <div className="focus-mode-switch" role="group" aria-label="数据模式">
        <button type="button" className={mode === 'real' ? 'selected' : ''} aria-pressed={mode === 'real'} onClick={() => onChangeMode('real')}>真实</button>
        <button type="button" className={mode === 'demo' ? 'selected' : ''} aria-pressed={mode === 'demo'} onClick={() => onChangeMode('demo')}>演示</button>
      </div>
    </section>}
  </div> : <details className="focus-card focus-card-quiet model-settings-card">
    <summary>模型配置</summary>
    {content}
  </details>;
}
