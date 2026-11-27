import { useEffect, useRef, useState, type FormEvent, type SyntheticEvent } from 'react';
import { ApiClientError } from '../api/client';
import {
  answerListeningTutorial, readListeningTutorial, startListeningTutorial,
  type ListeningTutorialItem, type ListeningTutorialStage, type ListeningTutorialState,
} from '../api/listeningTutorial';
import './listening-tutorial.css';

export function pauseOtherListeningClips(event: SyntheticEvent<HTMLAudioElement>) {
  const playing = event.currentTarget;
  playing.closest('.listening-page')?.querySelectorAll('audio').forEach(clip => {
    if (clip !== playing) clip.pause();
  });
}

function TutorialAudio({ url, label, range }: { url: string; label: string; range?: [number, number] }) {
  const ref = useRef<HTMLAudioElement>(null);
  const [error, setError] = useState('');
  const replay = () => {
    const player = ref.current;
    if (!player) return;
    if (player.error) player.load();
    if (player.readyState >= 1) player.currentTime = range?.[0] ?? 0;
    void player.play().catch(() => setError('无法播放，请确认音频已加载后重试。'));
  };
  return <div className="listening-tutorial-audio">
    <audio ref={ref} controls preload="metadata" aria-label={label}
      src={range ? `${url}#t=${range[0]},${range[1]}` : url}
      onPlay={event => {
        pauseOtherListeningClips(event);
        const player = event.currentTarget;
        if (range && (player.currentTime < range[0] || player.currentTime >= range[1])) player.currentTime = range[0];
      }}
      onTimeUpdate={event => {
        const player = event.currentTarget;
        if (range && !player.paused && player.currentTime >= range[1]) player.pause();
      }}
      onCanPlay={() => setError('')} onError={() => setError('音频加载失败。')} />
    <button type="button" className="focus-button-quiet" onClick={replay}>
      {range ? `播放指定片段 · ${range[0]}–${range[1]} 秒` : '从头播放'}
    </button>
    {error && <p role="alert">{error}</p>}
  </div>;
}

function TutorialQuestion({ item, stage, busy, onAnswer }: {
  item: ListeningTutorialItem; stage: 'practice' | 'transfer'; busy: boolean;
  onAnswer: (stage: ListeningTutorialStage, choice: number) => void;
}) {
  const [choice, setChoice] = useState<number | null>(null);
  const { feedback } = item;
  const title = stage === 'practice' ? '专项精听' : '独立迁移';
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (choice !== null && !feedback && !busy) onAnswer(stage, choice);
  };
  return <section className="listening-tutorial-step" aria-label={title}>
    <h4>{title}</h4>
    <p>{item.scenario}</p>
    <TutorialAudio url={item.audio_url} label={`${title}音频`} />
    <form onSubmit={submit}>
      <fieldset disabled={busy || !!feedback}>
        <legend lang="en">{item.question}</legend>
        {item.options.map((option, index) => <label className="listening-option" key={option} lang="en">
          <input type="radio" name={item.id} checked={(feedback ? feedback.selected_index : choice) === index}
            onChange={() => setChoice(index)} />{option}
        </label>)}
      </fieldset>
      {!feedback && <button type="submit" className="wb-btn primary" disabled={busy || choice === null}>
        {stage === 'practice' ? '提交精听作答' : '提交新题作答'}
      </button>}
    </form>
    {feedback && <div className="listening-result">
      <strong>{feedback.is_correct ? '本题回答正确' : '本题回答有误'}</strong>
      <p>你的答案：<span lang="en">{item.options[feedback.selected_index]}</span></p>
      <p>正确答案：<span lang="en">{item.options[feedback.correct_index]}</span></p>
      <blockquote lang="en">{feedback.transcript}</blockquote>
      <p>{feedback.explanation}</p>
      {stage === 'transfer' && <p>这次结果只记录你在新场景中的作答。长期掌握需要多次、间隔一段时间的新材料验证。</p>}
    </div>}
  </section>;
}

export function ListeningTutorialPanel({ sessionId, questionId, onClose }: {
  sessionId: string; questionId: string; onClose: () => void;
}) {
  const [tutorial, setTutorial] = useState<ListeningTutorialState | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(true);
  const [reload, setReload] = useState(0);
  const [choice, setChoice] = useState('');
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  useEffect(() => {
    const abort = new AbortController();
    setBusy(true);
    setError('');
    void startListeningTutorial(sessionId, questionId, abort.signal)
      .then(data => { if (!abort.signal.aborted) setTutorial(data); })
      .catch((reason: Error) => { if (!abort.signal.aborted) setError(reason.message); })
      .finally(() => { if (!abort.signal.aborted) setBusy(false); });
    return () => abort.abort();
  }, [sessionId, questionId, reload]);

  const submit = async (stage: ListeningTutorialStage, selection: string | number) => {
    setBusy(true);
    setError('');
    try {
      setTutorial(await answerListeningTutorial(sessionId, questionId, stage, selection));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '暂时无法保存，请重试。');
      if (reason instanceof ApiClientError && (reason.retryable || reason.status === 409)) {
        try {
          const saved = await readListeningTutorial(sessionId, questionId);
          if (saved) {
            setTutorial(saved);
            const recorded = stage === 'probe' ? saved.probe.answer : saved[stage]?.feedback?.selected_index;
            if (recorded === selection) setError('');
          }
        } catch { /* Keep the selection available for an identical retry. */ }
      }
    } finally {
      setBusy(false);
    }
  };

  return <section className="focus-card focus-card-quiet listening-tutorial" aria-label="错题专项教学">
    <header>
      <h3 ref={heading} tabIndex={-1}>错题专项教学</h3>
      <button type="button" className="focus-button-quiet" onClick={onClose}>收起教学</button>
    </header>
    {error && <p role="alert" className="wb-alert danger">{error}</p>}
    {!tutorial && (busy ? <p role="status">正在读取教学记录…</p> :
      <button type="button" className="wb-btn" onClick={() => setReload(n => n + 1)}>重试</button>)}
    {tutorial && <>
      <div className="listening-tutorial-step">
        <p lang="en"><strong>{tutorial.source.prompt}</strong></p>
        <p>正式作答：<span lang="en">{tutorial.source.selected_answer}</span> · 正确答案：<span lang="en">{tutorial.source.correct_answer}</span></p>
        <p lang="en">{tutorial.source.explanation}</p>
        <TutorialAudio url={tutorial.source.audio_url} label="原题证据音频"
          range={[tutorial.source.start_seconds, tutorial.source.end_seconds]} />
        <p>一次答错可以有不同原因。重听后，选最接近你当时经历的一项。</p>
        <ul>{tutorial.hypotheses.map(hypothesis => <li key={hypothesis.id}>
          {hypothesis.text} {hypothesis.status === 'self_reported' ? '（你的回顾）' : '（待确认）'}
        </li>)}</ul>
        <fieldset disabled={busy || tutorial.probe.answer !== null}>
          <legend>{tutorial.probe.question}</legend>
          {tutorial.probe.choices.map(option => <label className="listening-option" key={option.id}>
            <input type="radio" name={`listening-probe-${questionId}`}
              checked={(tutorial.probe.answer ?? choice) === option.id} onChange={() => setChoice(option.id)} />{option.label}
          </label>)}
        </fieldset>
        {tutorial.probe.answer === null ?
          <button type="button" className="wb-btn primary" disabled={busy || !choice}
            onClick={() => void submit('probe', choice)}>保存追问回答</button> :
          <p>{tutorial.probe.answer === 'unsure'
            ? `原因仍待确认。本次先尝试${tutorial.practice_skill}。`
            : `根据你的回顾，本次安排${tutorial.practice_skill}。原错题的原因仍需更多证据。`}</p>}
      </div>
      {tutorial.practice && <TutorialQuestion key={tutorial.practice.id} item={tutorial.practice}
        stage="practice" busy={busy} onAnswer={(stage, answer) => void submit(stage, answer)} />}
      {tutorial.transfer && <TutorialQuestion key={tutorial.transfer.id} item={tutorial.transfer}
        stage="transfer" busy={busy} onAnswer={(stage, answer) => void submit(stage, answer)} />}
      {tutorial.transfer_unavailable && <p>这类迁移素材都已派发过。本次已保存精听结果，暂无新题。</p>}
    </>}
  </section>;
}
