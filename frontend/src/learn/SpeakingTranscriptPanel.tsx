import { useEffect, useRef, useState, type RefObject } from 'react';
import type { AudioRange, SpeechReview, SpeechStatus, SpeechTranscript, TranscriptRecord } from './speakingTutorModel';

export function SpeakingPlayback({ blob, label = '播放本地录音', player, onError }: {
  blob: Blob;
  label?: string;
  player?: RefObject<HTMLAudioElement>;
  onError: () => void;
}) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    const value = URL.createObjectURL(blob);
    setUrl(value);
    return () => URL.revokeObjectURL(value);
  }, [blob]);
  return url ? <audio controls preload="metadata" src={url} ref={player} aria-label={label}
    onError={onError}
    onPlay={event => {
      const audio = event.currentTarget;
      audio.closest('.speaking-page')?.querySelectorAll('audio').forEach(other => { if (other !== audio) other.pause(); });
    }}
    onTimeUpdate={event => {
      const audio = event.currentTarget;
      if (audio.dataset.clipEnd && audio.currentTime >= Number(audio.dataset.clipEnd)) {
        audio.pause();
        delete audio.dataset.clipEnd;
      }
    }} /> : null;
}

export async function replaySpeakingRange(player: RefObject<HTMLAudioElement>, range: AudioRange) {
  const audio = player.current;
  if (!audio) return;
  audio.currentTime = range.start;
  audio.dataset.clipEnd = String(range.end);
  await audio.play();
}

export const speakingTime = (value: number) => {
  const min = Math.floor(value / 60);
  return String(min) + ':' + (value - min * 60).toFixed(2).padStart(5, '0');
};

const unavailable: SpeechStatus = {
  available: false, reason: '当前环境没有本机转写服务。可以回听录音并手动核对逐字稿。',
};
const confidenceLabels = { recognized: '已识别', low: '低可信 · 请回听', unrecognized: '无法识别 · 请回听' };

export function SpeakingTranscriptPanel({ blob, record, label, reviewAction, locked, onOriginal, onReview }: {
  blob: Blob;
  record: TranscriptRecord;
  label: string;
  reviewAction: string;
  locked?: boolean;
  onOriginal: (original: SpeechTranscript) => Promise<void>;
  onReview: (review: SpeechReview) => Promise<void>;
}) {
  const [status, setStatus] = useState<SpeechStatus | null>(null);
  const [working, setWorking] = useState('');
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(!record.review);
  const [manual, setManual] = useState(record.review?.source === 'manual' ? record.review.text : '');
  const [values, setValues] = useState(() =>
    record.review?.segments ?? record.original?.segments.map(segment => segment.text) ?? []);
  const player = useRef<HTMLAudioElement>(null);
  const original = record.original;
  const canEdit = editing && !locked;
  const usable = original?.segments.length ? values.some(value => value.trim()) : !!manual.trim();

  useEffect(() => {
    let alive = true;
    const request = window.verbaTrailSpeech?.status() ?? Promise.resolve(unavailable);
    void request.then(value => { if (alive) setStatus(value); })
      .catch(() => { if (alive) setStatus(unavailable); });
    return () => { alive = false; };
  }, []);

  async function transcribe() {
    if (!window.verbaTrailSpeech || working || original) return;
    setWorking('本机模型正在识别…');
    setError('');
    try {
      const result = await window.verbaTrailSpeech.transcribe(await blob.arrayBuffer());
      if ('error' in result) { setError(result.error); return; }
      await onOriginal(result);
      setValues(result.segments.map(segment => segment.text));
    } catch { setError('本机转写或保存失败。录音已保留，可以重试或手动核对。'); }
    finally { setWorking(''); }
  }

  async function submitReview() {
    if (!usable || !canEdit || working) return;
    const segments = original?.segments.length ? values.map(item => item.trim()) : undefined;
    setWorking('正在保存核对稿…');
    setError('');
    try {
      await onReview({
        text: segments ? segments.filter(Boolean).join('\n') : manual.trim(),
        segments, source: segments ? 'reviewed_model' : 'manual', reviewedAt: new Date().toISOString(),
        partial: !!segments?.some(item => !item),
      });
      setEditing(false);
    } catch { setError('核对稿未保存，请重试。'); }
    finally { setWorking(''); }
  }

  return <section className="speaking-transcript" aria-label={label}>
    <SpeakingPlayback blob={blob} label={label + '录音'} player={player}
      onError={() => setError('无法播放这段本地录音。')} />
    {!original && !locked && !record.review && <>
      {status && !status.available && <p className="focus-notice neutral">{status.reason}</p>}
      {status?.available && <button type="button" className="focus-button-secondary" disabled={!!working}
        onClick={() => void transcribe()}>本机转写</button>}
    </>}
    {working && <p role="status">{working}</p>}
    {error && <p role="alert" className="focus-notice danger">{error}</p>}
    {original && <details open={!record.review}>
      <summary>模型原始转写 · {original.model}</summary>
      <ol className="speaking-segments">
        {original.segments.map((segment, index) => <li key={index}>
          <div className="focus-actions">
            <button type="button" className="focus-button-quiet"
              onClick={() => void replaySpeakingRange(player, segment).catch(() => setError('无法回听该时间段。'))}>
              回听 {speakingTime(segment.start)}–{speakingTime(segment.end)}
            </button>
            <span data-confidence={segment.confidence}>{confidenceLabels[segment.confidence]}</span>
          </div>
          {segment.text && <p lang="en">{segment.text}</p>}
        </li>)}
      </ol>
    </details>}
    {record.review && <div>
      <h4>{record.review.source === 'manual' ? '已保存的手动逐字稿' : '已保存的核对稿'}</h4>
      <blockquote className="speaking-quote" lang="en">{record.review.text}</blockquote>
      {record.review.partial && <p>核对稿含空白片段，文字诊断只覆盖已核对内容。</p>}
      {!locked && !editing && <button type="button" className="focus-button-quiet" onClick={() => setEditing(true)}>重新核对转写</button>}
    </div>}
    {canEdit && <>
      <p>按录音核对原话，保留实际说出的重复和语病。听不清的片段可留空。</p>
      {original?.segments.length ? <div className="speaking-segments">
        {original.segments.map((segment, index) => <label key={index}>
          核对片段 {index + 1} · {speakingTime(segment.start)} · {confidenceLabels[segment.confidence]}
          <textarea lang="en" rows={2} maxLength={3000} disabled={!!working} value={values[index] ?? ''}
            onChange={event => setValues(previous => previous.map((value, i) => i === index ? event.target.value : value))} />
        </label>)}
      </div> : <label>手动逐字稿
        <textarea lang="en" rows={4} maxLength={12000} disabled={!!working} value={manual}
          onChange={event => setManual(event.target.value)} />
      </label>}
      <button type="button" className="focus-button" disabled={!usable || !!working} onClick={() => void submitReview()}>
        {reviewAction}
      </button>
    </>}
  </section>;
}
