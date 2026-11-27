import { useEffect, useRef, useState, useId } from 'react';
import { readWritingEvaluation, requestWritingEvaluation, type EvaluationStage, type WritingEvaluation } from '../api/writingEvaluation';

const verdicts = {
  revision: { improved: '有改善证据', partial: '部分改善', not_observed: '尚未观察到改善', insufficient_evidence: '证据不足' },
  transfer: { improved: '本次有运用证据', partial: '本次部分运用', not_observed: '本次尚未观察到运用', insufficient_evidence: '证据不足' },
};
const findings = { target: '训练目标', surface_only: '表面改写', new_issue: '新增问题', remaining_issue: '仍存在的问题', uncertainty: '尚待核对' };
const sources = { original: '原文', revision: '修订', transfer: '迁移作答' };
const reasons: Record<string, string> = {
  remote_disabled: '模型调用未启用。', model_unavailable: '目前没有可用的模型。',
  awaiting_consent: '可以授权模型查看本阶段的文字。',
  repeated_exposure: '本次材料已有派发记录，独立迁移证据不足。',
  budget_exhausted: '本次写作的模型预算不足。',
  invalid_model_output: '模型反馈的引用或结构未通过校验。',
  model_error: '模型暂时未返回可用反馈。', interrupted: '上次评价请求中断。',
};

export function WritingEvaluationPanel({ runId, learner, stage }: { runId: string; learner: string; stage: EvaluationStage }) {
  const [current, setCurrent] = useState<WritingEvaluation | null>(null);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const active = useRef(false);
  const gate = useRef(false);
  const title = useId();

  useEffect(() => {
    active.current = true;
    const controller = new AbortController();
    let timer: number | undefined;
    async function read() {
      try {
        const item = await readWritingEvaluation(runId, learner, stage, controller.signal);
        if (controller.signal.aborted) return;
        setCurrent(item);
        setError('');
        if (item.state === 'processing') timer = window.setTimeout(() => void read(), 2500);
      } catch {
        if (!controller.signal.aborted) setError('暂时无法读取语义反馈。');
      }
    }
    void read();
    return () => {
      active.current = false;
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [runId, learner, stage, refresh]);

  async function submit() {
    if (gate.current || !consent || !current?.can_request) return;
    gate.current = true;
    setBusy(true);
    setConsent(false);
    setError('');
    try {
      const item = await requestWritingEvaluation(runId, learner, stage);
      if (!active.current) return;
      setCurrent(item);
      if (item.state === 'processing') setRefresh(value => value + 1);
    } catch {
      if (active.current) {
        setError('暂时无法确认评价状态，正在重新读取记录。');
        setRefresh(value => value + 1);
      }
    } finally {
      gate.current = false;
      if (active.current) setBusy(false);
    }
  }

  return <section className="focus-card focus-card-quiet" aria-labelledby={title} aria-busy={busy}>
    <h3 id={title}>{stage === 'revision' ? '修订语义反馈' : '独立迁移语义反馈'}</h3>
    {error && <p role="alert">{error} <button type="button" className="focus-button-quiet" disabled={busy}
      onClick={() => { setError(''); setRefresh(value => value + 1); }}>重新读取反馈</button></p>}
    {busy || current?.state === 'processing' ? <p role="status">正在核对本阶段的文字…</p> :
      current?.result ? <>
        <p><strong>{verdicts[stage][current.result.verdict]}</strong> · 本次作答的候选反馈</p>
        {current.result.findings.map((finding, index) => <article className="assessment-writing-observation" key={index}>
          <h4>{findings[finding.kind]}</h4>
          <p>{finding.explanation}</p>
          {finding.citations.map((cite, citationIndex) => <div key={citationIndex}>
            <small>{sources[cite.source]}</small><blockquote lang="en">{cite.quote}</blockquote>
          </div>)}
        </article>)}
        <p><strong>下一步</strong> · {current.result.next_step}</p>
        <p>这份反馈只描述本次作答，长期掌握仍需在新材料和之后的练习中验证。</p>
      </> : <p>{current ? `语义尚未评价。 ${reasons[current.reason ?? ''] ?? ''}` : error ? '语义反馈状态待核对。' : '正在读取反馈…'}</p>}
    {!busy && current?.can_request && <>
      <label className="assessment-writing-model-consent">
        <input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
        {stage === 'revision' ? '允许向已配置模型发送原题、正式作文、诊断目标、追问回答和正式修订'
          : '允许向已配置模型发送迁移材料、训练目标和本次独立作答'}
      </label>
      <button type="button" className="focus-button-secondary" disabled={!consent} onClick={() => void submit()}>
        {stage === 'revision' ? '评价正式修订' : '评价迁移作答'}
      </button>
    </>}
  </section>;
}
