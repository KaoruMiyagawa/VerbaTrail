import React, { useCallback, useMemo, useState } from 'react';
import { LearnerOverview } from './LearnerOverview';
import { listKnowledgeStates, listLearningHistory, startEvidenceRevalidation } from '../api/profile';
import { listReviews } from '../api/reviews';
import type { KnowledgeState, LearningHistoryEvent, ReviewItem } from '../api/types';
import { evidenceValidityLabel, learnerEvidenceValidityReason } from '../evidenceValidity';
import { useApiResource } from '../learning-workspace/useApiResource';
import type { WorkspaceId } from '../app-shell/navigation';
import { MobileSegment } from '../app-shell/MobileSegment';

const LEARNER_ID = 'default_learner';

function formatDate(value?: string | null): string {
  if (!value || Number.isNaN(Date.parse(value))) return '暂无记录';
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
}

function learningStatus(value: KnowledgeState['status']): string {
  switch (value) {
    case 'stable': return '当前迁移验证通过';
    case 'transfer_verified': return '独立迁移验证通过';
    case 'needs_practice': return '需要继续学习';
    case 'needs_diagnosis': return '需要进一步诊断';
    case 'insufficient_evidence': return '证据还不充分';
  }
}

function retentionStatus(value?: KnowledgeState['retention_status']): string {
  switch (value) {
    case 'review_due': return '已安排延迟复习';
    case 'delayed_check_passed': return '已获得延迟保持证据';
    case 'review_failed': return '最近复习需要继续学习';
    default: return '尚未获得延迟保持证据';
  }
}

function HistoryNotice({ state, retry }: { state: { status: string; error?: unknown }; retry: () => void }) {
  if (state.status === 'loading') return <div role="status" className="focus-notice neutral">正在读取服务端学习记录…</div>;
  if (state.status === 'error') return <div role="alert" className="focus-notice danger">学习档案读取失败。真实模式不会用演示数据替代。<button className="focus-button-quiet" onClick={retry}>重试读取</button></div>;
  return null;
}

export const FocusProfileWorkspace: React.FC<{
  onNavigateWorkspace: (workspace: WorkspaceId) => void;
}> = ({ onNavigateWorkspace }) => {
  const [revalidationBusy, setRevalidationBusy] = useState<string | null>(null);
  const [revalidationNotice, setRevalidationNotice] = useState<string | null>(null);
  const [view, setView] = useState<'progress' | 'records'>('progress');
  const loadStates = useCallback((signal: AbortSignal) => listKnowledgeStates(LEARNER_ID, signal), []);
  const loadHistory = useCallback((signal: AbortSignal) => listLearningHistory(LEARNER_ID, 100, signal), []);
  const loadPending = useCallback((signal: AbortSignal) => listReviews({ learner_id: LEARNER_ID, status: 'pending' }, signal), []);
  const states = useApiResource<KnowledgeState[]>(loadStates);
  const history = useApiResource<LearningHistoryEvent[]>(loadHistory);
  const reviews = useApiResource<ReviewItem[]>(loadPending);

  const transferByTopic = useMemo(() => {
    const map = new Map<string, LearningHistoryEvent>();
    if (history.state.status === 'success') {
      for (const event of history.state.data) {
        if (event.kind === 'transfer_check' && !map.has(event.topic_id)) map.set(event.topic_id, event);
      }
    }
    return map;
  }, [history.state]);
  const nextReviewByTopic = useMemo(() => {
    const map = new Map<string, ReviewItem>();
    if (reviews.state.status === 'success') {
      for (const item of reviews.state.data) if (!map.has(item.topic_id)) map.set(item.topic_id, item);
    }
    return map;
  }, [reviews.state]);

  const allEvents = history.state.status === 'success' ? history.state.data : [];
  const beginRevalidation = async (item: KnowledgeState) => {
    if (!item.exam_variant || revalidationBusy) return;
    setRevalidationBusy(item.topic_id);
    setRevalidationNotice(null);
    try {
      const result = await startEvidenceRevalidation({
        topic_id: item.topic_id,
        learner_id: item.learner_id,
        exam_variant: item.exam_variant,
        idempotency_key: crypto.randomUUID(),
      });
      setRevalidationNotice(result.message);
      if (result.available && result.session) {
        // The learning workspace restores only the server-issued active session ID.
        // Persist this returned ID before navigation so revalidation opens the
        // corrected assigned question instead of an empty topic picker.
        window.sessionStorage.setItem('unlearnloop.real.active-session.v1', result.session.id);
        onNavigateWorkspace('learning');
      }
    } catch (error) {
      setRevalidationNotice(error instanceof Error ? error.message : '重新验证请求失败；原学习记录已保留。');
    } finally {
      setRevalidationBusy(null);
      void states.retry();
      void history.retry();
    }
  };
  return <div className="focus-page focus-profile-page study-journal" data-journal-view={view}>
    <div className="focus-page-content">
      <header className="focus-page-header">
        <div className="focus-eyebrow">YOUR LEARNING RECORD · REAL API</div>
        <h1 className="focus-page-title" data-workspace-heading tabIndex={-1}>
          <span className="journal-desktop-title">看见哪些理解经过了验证，也看见还缺什么证据。</span>
          <span className="journal-mobile-title">学习档案</span>
        </h1>
        <p className="focus-page-subtitle">当前迁移通过与长期保持是不同证据。一次延迟复习通过，也不能证明永久掌握。</p>
      </header>
      {revalidationNotice && <div className="focus-notice neutral" role="status">{revalidationNotice}</div>}

      {(states.state.status === 'success' || history.state.status === 'success') && <section className="journal-summary profile-summary" aria-label="学习记录一览">
        <div><p>知识点记录</p><strong>{states.state.status === 'success' ? states.state.data.length : '—'}<span> 个</span></strong></div>
        <div><p>近期学习活动</p><strong>{history.state.status === 'success' ? allEvents.length : '—'}<span> 条</span></strong></div>
      </section>}
      <MobileSegment name="档案视图" options={[{ id: 'progress', label: '学习进展' }, { id: 'records', label: '活动记录' }]}
        value={view} onChange={setView} />

      <div className="profile-progress">
      <LearnerOverview learnerId={LEARNER_ID} />

      <section className="focus-page-section journal-panel" aria-labelledby="knowledge-record-title">
        <div className="focus-review-section-heading"><div><h2 id="knowledge-record-title">知识点进展</h2><p>状态、保持记录和复习安排来自服务端。</p></div></div>
        <HistoryNotice state={states.state} retry={() => void states.retry()} />
        <HistoryNotice state={reviews.state} retry={() => void reviews.retry()} />
        {states.state.status === 'success' && states.state.data.length === 0 && <div className="focus-empty journal-empty">
          <strong>还没有知识点记录</strong><p>完成练习和独立迁移后，可以在这里回看。</p>
          <button type="button" className="focus-button-quiet" onClick={() => onNavigateWorkspace('discover')}>浏览练习</button>
        </div>}
        {states.state.status === 'success' && states.state.data.length > 0 && <div className="focus-profile-list">
          {states.state.data.map((item) => {
            const transfer = transferByTopic.get(item.topic_id);
            const nextReview = nextReviewByTopic.get(item.topic_id);
            return <article className="focus-profile-topic" key={item.id}>
              <div className="focus-profile-topic-heading"><div><h3>{item.topic_title}</h3><p>{learningStatus(item.status)}</p></div><span className={`focus-state-tag ${item.retention_status === 'delayed_check_passed' ? 'verified' : ''}`}>{retentionStatus(item.retention_status)}</span></div>
              <dl className="focus-profile-facts">
                <div><dt>最近迁移验证</dt><dd>{transfer ? `${formatDate(transfer.occurred_at)} · ${transfer.summary}` : item.last_transfer_attempt_id ? `已记录作答 ${item.last_transfer_attempt_id}` : '暂无独立迁移记录'}</dd></div>
                <div><dt>延迟复习通过</dt><dd>{item.retention_evidence_count ?? 0} 次 · 最近有效证据 {formatDate(item.last_retention_verified_at)}</dd></div>
                <div><dt>下次复习</dt><dd>{nextReview ? `${formatDate(nextReview.scheduled_for)} · ${nextReview.is_due ? '已到期' : '尚未到期'}` : '当前没有待办计划'}</dd></div>
                <div><dt>长期保持</dt><dd>尚未证明长期保持；复习记录仅代表已获得的延迟证据。</dd></div>
              </dl>
              {item.revalidation_available && <div className="focus-notice warning">
                <strong>历史验证证据需要重新核对</strong>
                <p>{learnerEvidenceValidityReason(item.evidence_validity_status ?? 'review_required', item.evidence_validity_reason)}</p>
                <button className="focus-button" disabled={!item.exam_variant || revalidationBusy !== null} onClick={() => void beginRevalidation(item)}>
                  {revalidationBusy === item.topic_id ? '正在创建新学习会话…' : '开始重新验证'}
                </button>
              </div>}
              {item.unresolved_error_reasons && item.unresolved_error_reasons.length > 0
                ? <details className="focus-disclosure"><summary>仍待验证的可能原因（{item.unresolved_error_reasons.length}）</summary><div className="focus-disclosure-content">{item.unresolved_error_reasons.map((reason, index) => <div className="focus-reason" key={`${reason.title}-${index}`}><strong>{reason.title}</strong><p>{reason.summary}</p><small>当前判断：{reason.status} · 仍需结合新证据确认</small></div>)}</div></details>
                : <p className="focus-help">当前没有由服务端标记为待验证的错误原因。</p>}
            </article>;
          })}
        </div>}
      </section>
      </div>

      <section className="focus-page-section journal-panel profile-records" aria-labelledby="history-title">
        <div className="focus-review-section-heading"><div><h2 id="history-title">学习历史</h2><p>按时间记录作答、诊断、迁移验证和复习。原始答案和内部评分规则不会显示。</p></div></div>
        <HistoryNotice state={history.state} retry={() => void history.retry()} />
        {history.state.status === 'success' && allEvents.length === 0 && <div className="focus-empty journal-empty">练习、诊断和复习完成后，记录会出现在这里。</div>}
        {history.state.status === 'success' && allEvents.length > 0 && <ol className="focus-timeline">
          {allEvents.map((event) => <li className="focus-timeline-item" key={event.id}>
            <span className="focus-timeline-dot" aria-hidden="true" />
            <div className="focus-timeline-main"><div className="focus-timeline-heading"><strong>{event.title}</strong><time dateTime={event.occurred_at}>{formatDate(event.occurred_at)}</time></div><div className="focus-timeline-topic">{event.topic_title}</div><p>{event.summary}</p>{event.evidence_validity_status && event.evidence_validity_status !== 'eligible' && <div className="focus-notice warning">证据状态：{evidenceValidityLabel(event.evidence_validity_status)}。{learnerEvidenceValidityReason(event.evidence_validity_status, event.evidence_validity_reason)}</div>}<details className="focus-disclosure"><summary>查看证据摘要</summary><div className="focus-disclosure-content">{event.evidence_summary}</div></details></div>
            {event.kind === 'writing_submission' && <button className="focus-button-quiet"
              onClick={() => onNavigateWorkspace('writing')}>打开写作工作区</button>}
            {event.kind === 'speaking_practice' && <button className="focus-button-quiet"
              onClick={() => onNavigateWorkspace('speaking')}>查看本地录音状态</button>}
          </li>)}
        </ol>}
      </section>
      <div className="focus-actions journal-footer"><button className="focus-button" onClick={() => onNavigateWorkspace('review')}>前往复习中心</button><button className="focus-button-quiet" onClick={() => onNavigateWorkspace('home')}>返回首页</button></div>
    </div>
  </div>;
};
