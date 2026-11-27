import type { ListeningAnswer, ListeningKind, ListeningQuestion } from '../api/listening';

export const listeningKinds: Record<ListeningKind, string> = {
  single_choice: '单项选择',
  multi_select: '多项选择',
  table_fill: '表格填空',
  sentence_fill: '句子填空',
  matching: '信息匹配',
};

export function isListeningAnswer(question: ListeningQuestion, value: unknown, complete = false): value is ListeningAnswer {
  if (question.kind === 'multi_select') {
    return Array.isArray(value) && value.length <= (question.select_count ?? 0)
      && (!complete || value.length === question.select_count)
      && new Set(value).size === value.length && value.every(option => question.options.includes(option));
  }
  if (typeof value !== 'string') return false;
  if (question.max_words) return value.length <= 240 && (!complete || /[\p{L}\p{N}]/u.test(value));
  return question.options.includes(value);
}

export function formatListeningAnswer(answer?: ListeningAnswer) {
  return Array.isArray(answer) ? answer.join(' / ') : answer;
}

export function ListeningAnswerField({ question, answer, disabled, onAnswer }: {
  question: ListeningQuestion;
  answer?: ListeningAnswer;
  disabled: boolean;
  onAnswer: (value: ListeningAnswer) => void;
}) {
  const hintId = question.id + '-instructions';
  if (question.max_words) {
    const input = <input type="text" className="listening-input" lang="en" aria-label={question.table_row?.join(' · ') ?? '第 ' + question.number + ' 题填空'}
      aria-describedby={hintId} value={typeof answer === 'string' ? answer : ''} disabled={disabled}
      maxLength={240} autoComplete="off" spellCheck={false} onChange={event => onAnswer(event.target.value)} />;
    return <>
      <p id={hintId} className="listening-item-instructions">
        {listeningKinds[question.kind]} · 最多 {question.max_words} 个词或数字单位
      </p>
      {question.table_row ? <table className="listening-fill-table" lang="en">
        <thead><tr><th scope="col">Item</th><th scope="col">{question.table_row[1]}</th></tr></thead>
        <tbody><tr><th scope="row">{question.table_row[0]}</th><td>{input}</td></tr></tbody>
      </table> : input}
    </>;
  }
  if (question.kind === 'matching') {
    return <>
      <p id={hintId} className="listening-item-instructions">信息匹配 · 每个匹配项独立计分</p>
      <select className="listening-input" lang="en" aria-label={question.prompt} aria-describedby={hintId}
        value={typeof answer === 'string' ? answer : ''} disabled={disabled} onChange={event => onAnswer(event.target.value)}>
        <option value="" lang="zh">请选择对应信息</option>
        {question.options.map(option => <option value={option} key={option}>{option}</option>)}
      </select>
    </>;
  }
  const multi = question.kind === 'multi_select';
  const selected = Array.isArray(answer) ? answer : [];
  return <>
    <p id={hintId} className="listening-item-instructions">
      {multi ? '多项选择 · 选 ' + question.select_count + ' 项 · 全部选对得 1 分' : '单项选择 · 选 1 项'}
    </p>
    {question.options.map(option => <label key={option} className="listening-option" lang="en">
      <input type={multi ? 'checkbox' : 'radio'} name={question.id} value={option}
        checked={multi ? selected.includes(option) : answer === option} aria-describedby={hintId}
        disabled={disabled || (multi && selected.length === question.select_count && !selected.includes(option))}
        onChange={event => onAnswer(!multi ? option : event.target.checked
          ? [...selected, option] : selected.filter(value => value !== option))} />
      <span>{option}</span>
    </label>)}
  </>;
}
