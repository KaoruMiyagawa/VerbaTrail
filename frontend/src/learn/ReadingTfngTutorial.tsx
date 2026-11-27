import { useCallback, useEffect, useRef, useState } from 'react';
import { readingApi, type ReadingItem, type ReadingItemResult, type ReadingTutorial,
  type ReadingTutorialAnswer, type ReadingTutorialQuestion } from '../api/reading';
import { useApiResource } from '../learning-workspace/useApiResource';

const phaseLabels = { followup: '区分性追问', practice: '针对性练习', transfer: '独立迁移' };
const hypothesisLabels = { candidate: '待区分', supported: '本次有限支持', insufficient_evidence: '证据不足' };
const draftKey = (caseId: string, turn: number) => `reading:tutorial-draft:${caseId}:${turn}`;

export function ReadingTfngTutorial({ articleId, learner, item, original, relationship, onClose }: {
  articleId: string; learner: string; item: ReadingItem; original: ReadingItemResult; relationship: string; onClose: () => void;
}) {
  const load = useCallback((signal: AbortSignal) => readingApi.tutorial(articleId, item.id, learner, signal),
    [articleId, item.id, learner]);
  const { state, retry } = useApiResource(load);
  const [latest, setLatest] = useState<ReadingTutorial | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const gate = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const panel = useRef<HTMLElement>(null);
  const current = latest ?? (state.status === 'success' ? state.data : null);
  const ready = latest !== null || state.status === 'success';
  const active = current?.question;
  const answers = current?.answers ?? [];
  const recent = answers[answers.length - 1];
  const result = current?.state === 'transfer_complete'
    ? recent?.is_correct ? '本次独立迁移通过' : '本次独立迁移未通过'
    : current?.state === 'transfer_unavailable' ? '练习已通过，暂无新迁移材料'
      : current?.state === 'practice_incomplete' ? '本次练习尚未通过' : null;

  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: 'start', behavior: 'instant' });
  }, []);

  useEffect(() => {
    if (!latest) return;
    const target = panel.current?.querySelector<HTMLElement>('.reading-tutorial-question h3, .reading-tutorial-outcome');
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: 'start', behavior: 'instant' });
  }, [latest]);

  useEffect(() => {
    if (!current) return;
    try {
      for (const entry of current.answers) localStorage.removeItem(draftKey(current.case_id, entry.question.turn));
    } catch { /* Server records still restore when local storage is unavailable. */ }
  }, [current]);

  async function perform(action: () => Promise<ReadingTutorial>) {
    if (gate.current) return;
    gate.current = true;
    setBusy(true);
    setError('');
    try {
      setLatest(await action());
    } catch (cause) {
      const restored = await readingApi.tutorial(articleId, item.id, learner).catch(() => null);
      if (restored) setLatest(restored);
      setError(cause instanceof Error ? cause.message : '暂时无法保存，请重试。');
    } finally {
      gate.current = false;
      setBusy(false);
    }
  }

  const label = (id: string) => item.options.find(option => option.id === id)?.text ?? id;
  return <section className="focus-card reading-tutorial" aria-labelledby="reading-tutorial-title" ref={panel}>
    <header className="reading-tutorial-heading">
      <h2 id="reading-tutorial-title" ref={heading} tabIndex={-1}>第 {item.number} 题专项教学</h2>
      <button type="button" className="focus-button-quiet" onClick={onClose}>返回错题</button>
    </header>
    <section aria-label="已观察到的事实" className="reading-tutorial-source">
      <h3>原题作答</h3>
      <p lang="en">{item.prompt}</p>
      <p>我的答案 <b lang="en">{label(original.selected_option)}</b> · 正确答案 <b lang="en">{label(original.correct_option)}</b></p>
      <blockquote lang="en">{original.evidence.quote}</blockquote>
      <p className="reading-meta">段落 {original.evidence.paragraph} · {relationship}</p>
      <p lang="en">{original.explanation}</p>
    </section>
    {!ready && state.status !== 'error' && <p role="status">正在读取教学进度…</p>}
    {!ready && state.status === 'error' && <p role="alert">暂时无法读取教学进度。 <button type="button"
      className="reading-text-button" onClick={() => void retry()}>重试读取</button></p>}
    {error && <p role="alert">{error}</p>}
    {ready && !current && <button type="button" className="focus-button" disabled={busy}
      onClick={() => void perform(() => readingApi.startTutorial(articleId, item.id, learner))}>开始区分性追问</button>}
    {current && <>
      <section className="reading-tutorial-hypotheses" aria-label="待区分的原因">
        <h3>待区分的原因</h3>
        <ul>{current.hypotheses.map(hypothesis => <li key={hypothesis.id}>
          <b>{hypothesis.name}</b> <span className="reading-meta">{hypothesisLabels[hypothesis.status]}</span>
          <p>{hypothesis.description}</p>
          <p className="reading-meta">{hypothesis.evidence[hypothesis.evidence.length - 1]?.summary}</p>
        </li>)}</ul>
        <p className="reading-meta">依据已审核的追问选项更新证据。{current.uncertainty}</p>
      </section>
      {result && <h3 role="status" tabIndex={-1} className="reading-tutorial-outcome">{result}</h3>}
      {answers.length > 0 && <section aria-label="已完成的步骤" className="reading-tutorial-history">
        {answers.map(entry => <details key={entry.question.turn} open={entry === recent || undefined}>
          <summary>{phaseLabels[entry.question.phase]} · {entry.is_correct ? '答对' : entry.question.phase === 'followup' ? '已记录' : '待复核'}</summary>
          <AnswerReview entry={entry} />
        </details>)}
      </section>}
      {active ? <TutorialQuestion key={active.turn} question={active} guidance={current.guidance} busy={busy}
        storageKey={draftKey(current.case_id, active.turn)}
        onSubmit={answer => void perform(() => readingApi.answerTutorial(articleId, item.id, learner, active, answer))} />
        : <p>{current.guidance}</p>}
    </>}
  </section>;
}

function AnswerReview({ entry }: { entry: ReadingTutorialAnswer }) {
  const label = (id: string) => entry.question.options.find(option => option.id === id)?.text ?? id;
  return <div className="reading-feedback">
    <p lang="en">{entry.question.prompt}</p>
    <p>我的选择 <b lang="en">{label(entry.answer)}</b></p>
    <p>依据原文 <b lang="en">{label(entry.correct_option)}</b></p>
    <p lang="en">{entry.explanation}</p>
    <blockquote lang="en">{entry.quote}</blockquote>
  </div>;
}

function TutorialQuestion({ question, guidance, busy, storageKey, onSubmit }: {
  question: ReadingTutorialQuestion; guidance: string; busy: boolean; storageKey: string; onSubmit: (answer: string) => void;
}) {
  const [answer, setAnswer] = useState(() => {
    try { return question.options.find(option => option.id === localStorage.getItem(storageKey))?.id ?? ''; }
    catch { return ''; }
  });
  return <form className="reading-tutorial-question" data-phase={question.phase} onSubmit={event => {
    event.preventDefault();
    if (answer && !busy) onSubmit(answer);
  }}>
    <h3 tabIndex={-1}>{phaseLabels[question.phase]}</h3>
    <p>{guidance}</p>
    <blockquote lang="en">{question.material}</blockquote>
    <fieldset disabled={busy} lang="en">
      <legend>{question.prompt}</legend>
      {question.options.map(option => <label key={option.id} className="reading-option">
        <input type="radio" name="reading-tutorial-answer" value={option.id} checked={answer === option.id}
          onChange={() => {
            setAnswer(option.id);
            try { localStorage.setItem(storageKey, option.id); } catch { /* Keep the live selection. */ }
          }} />{option.text}
      </label>)}
    </fieldset>
    <button type="submit" className="focus-button" disabled={!answer || busy}>
      {busy ? '保存中…' : `提交${phaseLabels[question.phase]}`}
    </button>
  </form>;
}
