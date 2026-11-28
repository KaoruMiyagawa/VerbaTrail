import { useState } from 'react';
import type { SpeakingPart, SpeakingPrompt } from '../api/speaking';
import { MODE_PART, promptKey, SPEAKING_MODES, SPEAKING_TOPICS, type SpeakingMode, type SpeakingRun } from './speakingPractice';

export type SpeakingProgress = 'new' | 'active' | 'recorded' | 'trained';
const PROGRESS: Record<SpeakingProgress, string> = {
  new: '未开始', active: '进行中', recorded: '已有作答', trained: '已完成独立迁移',
};
const ACTION: Record<SpeakingMode, string> = {
  free: '练习此题', part1: '从此题开始连续问答', part2: '开始计时主题卡',
  part3: '从此题开始深度讨论', mock: '开始此主题模拟',
};

export function SpeakingCatalogue({ catalogue, runs, progress, disabled, onStart, onOpen }: {
  catalogue: SpeakingPrompt[];
  runs: SpeakingRun[];
  progress: Map<string, SpeakingProgress>;
  disabled: boolean;
  onStart: (mode: SpeakingMode, prompt: SpeakingPrompt) => void;
  onOpen: (run: SpeakingRun) => void;
}) {
  const [mode, setMode] = useState<SpeakingMode>('free');
  const [part, setPart] = useState<SpeakingPart | 'all'>(1);
  const [topic, setTopic] = useState('all');
  const [status, setStatus] = useState('all');
  const relevantPart = MODE_PART[mode] ?? part;
  const filtered = catalogue.filter(prompt => (relevantPart === 'all' || prompt.part === relevantPart)
    && (topic === 'all' || prompt.topic === topic) && (status === 'all' || (progress.get(promptKey(prompt)) ?? 'new') === status));

  return <>
    <section className="focus-card speaking-card" aria-labelledby="speaking-catalogue-title">
      <h2 id="speaking-catalogue-title">原创口语题库</h2>
      <div className="speaking-filters">
        <label><span id="speaking-mode-label">练习模式</span><select aria-labelledby="speaking-mode-label" value={mode}
          onChange={event => setMode(event.target.value as SpeakingMode)}>
          {Object.entries(SPEAKING_MODES).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
        </select></label>
        <label><span id="speaking-part-label">Part</span><select aria-labelledby="speaking-part-label"
          value={relevantPart} disabled={MODE_PART[mode] !== null}
          onChange={event => setPart(event.target.value === 'all' ? 'all' : Number(event.target.value) as SpeakingPart)}>
          <option value="all">全部 Part</option>
          {[1, 2, 3].map(value => <option key={value} value={value}>Part {value}</option>)}
        </select></label>
        <label><span id="speaking-topic-label">主题</span><select aria-labelledby="speaking-topic-label" value={topic}
          onChange={event => setTopic(event.target.value)}>
          <option value="all">全部主题</option>
          {Object.entries(SPEAKING_TOPICS).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
        </select></label>
        <label><span id="speaking-progress-label">练习进度</span><select aria-labelledby="speaking-progress-label" value={status}
          onChange={event => setStatus(event.target.value)}>
          <option value="all">全部进度</option>
          {Object.entries(PROGRESS).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
        </select></label>
      </div>
      {mode === 'mock' && <p>按所选主题依次完成 Part 1 问答、Part 2 主题卡和配套 Part 3 讨论。此为 VerbaTrail 原创训练模式。</p>}
      {mode === 'part3' && <p>从选中的问题开始，依次完成同一主题卡下的讨论问题。</p>}
      {mode === 'part1' && <p>从选中的问题开始，依次回答本主题的 Part 1 问题。</p>}
      {catalogue.length > 0 && !filtered.length && <p role="status">当前筛选下没有题目。</p>}
      <ul className="speaking-catalogue">
        {filtered.map(prompt => {
          const key = promptKey(prompt);
          const title = 'speaking-question-' + prompt.id + '-' + prompt.version;
          const linked = prompt.card_id && catalogue.find(card => card.id === prompt.card_id && card.version === prompt.version);
          return <li className="focus-card focus-card-quiet" key={key}>
            <article aria-labelledby={title}>
              <p className="speaking-item-meta">Part {prompt.part} · {SPEAKING_TOPICS[prompt.topic]} · {PROGRESS[progress.get(key) ?? 'new']}</p>
              <h3 id={title} lang="en">{prompt.text}</h3>
              {linked && <p className="speaking-item-meta">关联主题卡 · <span lang="en">{linked.text}</span></p>}
              {prompt.cue_points && mode !== 'mock' && <details>
                <summary>主题卡提示要点 · 准备 1 分钟 · 回答 2 分钟</summary>
                <ul lang="en">{prompt.cue_points.map(cue => <li key={cue.text}>{cue.text}</li>)}</ul>
              </details>}
              <button type="button" className="focus-button-secondary" disabled={disabled}
                onClick={() => onStart(mode, prompt)}>{ACTION[mode]}</button>
            </article>
          </li>;
        })}
      </ul>
    </section>
    <section className="focus-card speaking-card" aria-labelledby="speaking-run-history">
      <h2 id="speaking-run-history">本机练习轮次</h2>
      {!runs.length && <p>开始练习后，题序和作答进度会记录在这里。</p>}
      {runs.map(run => {
        const answered = run.steps.filter(step => !!step.recordingId).length;
        return <article className="speaking-recording" key={run.id}>
          <h3>{SPEAKING_MODES[run.mode]} · {SPEAKING_TOPICS[run.steps[0].prompt.topic]}</h3>
          <p>{new Date(run.updatedAt).toLocaleString()} · {answered}/{run.steps.length} 已作答</p>
          <button type="button" className="focus-button-secondary" disabled={disabled}
            onClick={() => onOpen(run)}>{run.completedAt ? '查看本轮回答' : '继续练习'}</button>
        </article>;
      })}
    </section>
  </>;
}
