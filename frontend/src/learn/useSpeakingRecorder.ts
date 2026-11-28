import { useEffect, useRef, useState } from 'react';
import type { SpeakingTake } from './speakingTutorModel';

// The three stages share the physical microphone.
let microphoneOwner: symbol | undefined;

export function useSpeakingRecorder() {
  const [status, setStatus] = useState<'idle' | 'starting' | 'recording' | 'saving'>('idle');
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const owner = useRef(Symbol('speaking microphone'));
  const recorder = useRef<MediaRecorder>();
  const media = useRef<MediaStream>();
  const started = useRef(0);
  const limit = useRef(600);
  const mounted = useRef(false);
  const retry = useRef<(() => Promise<void>)>();
  const state = useRef<'idle' | 'starting' | 'recording' | 'saving'>('idle');

  function transition(next: typeof status) {
    state.current = next;
    if (mounted.current) setStatus(next);
  }

  function release() {
    media.current?.getTracks().forEach(track => { track.onended = null; track.stop(); });
    media.current = undefined;
    if (microphoneOwner === owner.current) microphoneOwner = undefined;
    recorder.current = undefined;
  }

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (recorder.current && recorder.current.state !== 'inactive') recorder.current.stop();
      release();
    };
  }, []);

  useEffect(() => {
    if (status !== 'recording') return;
    const stopAtLimit = () => { if (recorder.current?.state === 'recording') recorder.current.stop(); };
    const clock = window.setInterval(() => {
      const elapsed = (performance.now() - started.current) / 1000;
      setSeconds(Math.min(limit.current, Math.floor(elapsed)));
    }, 250);
    const deadline = window.setTimeout(stopAtLimit, Math.max(0, limit.current * 1000 - (performance.now() - started.current)));
    return () => { window.clearInterval(clock); window.clearTimeout(deadline); };
  }, [status]);

  function save(action: () => Promise<void>) {
    retry.current = async () => {
      transition('saving');
      try {
        await action();
        retry.current = undefined;
        if (mounted.current) { setPending(false); setError(''); }
      } catch {
        if (mounted.current) {
          setPending(true);
          setError('录音保存失败。录音暂留在此页面，请重试保存。');
        }
      } finally { transition('idle'); }
    };
    void retry.current();
  }

  async function start(onCapture: (take: SpeakingTake) => Promise<void>, maxSeconds = 600) {
    if (state.current !== 'idle' || retry.current) return;
    if (microphoneOwner) { setError('请先结束当前正在进行的口语录音。'); return; }
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('录音需要安全环境（localhost 或 HTTPS）和支持麦克风录制的浏览器。');
      return;
    }
    microphoneOwner = owner.current;
    transition('starting');
    setError('');
    try {
      const acquired = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mounted.current || microphoneOwner !== owner.current) {
        acquired.getTracks().forEach(track => track.stop());
        return;
      }
      media.current = acquired;
      limit.current = maxSeconds;
      const instance = new MediaRecorder(acquired);
      const chunks: Blob[] = [];
      let interrupted = false;
      recorder.current = instance;
      function interrupt(message: string) {
        interrupted = true;
        if (mounted.current) setError(message);
        if (instance.state !== 'inactive') instance.stop();
      }
      acquired.getAudioTracks().forEach(track => {
        track.onended = () => interrupt('麦克风已断开，请重新录制。');
      });
      instance.onerror = () => interrupt('录音设备出现错误，请检查麦克风并重试。');
      instance.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
      instance.onstop = () => {
        const elapsed = Math.min(limit.current, Math.max(0, (performance.now() - started.current) / 1000));
        release();
        if (!mounted.current) return;
        if (interrupted) { transition('idle'); return; }
        const blob = new Blob(chunks, { type: instance.mimeType || chunks[0]?.type });
        if (!blob.size || elapsed < 0.1) {
          setError('录音为空或时间太短，请重新录制。');
          transition('idle');
          return;
        }
        const take = {
          id: crypto.randomUUID(), blob, seconds: Number(elapsed.toFixed(2)), recordedAt: new Date().toISOString(),
        };
        save(() => onCapture(take));
      };
      started.current = performance.now();
      setSeconds(0);
      instance.start();
      transition('recording');
    } catch (failure) {
      release();
      if (mounted.current) {
        const name = failure instanceof DOMException ? failure.name : '';
        setError(name === 'NotAllowedError' ? '麦克风权限被拒绝，请在浏览器设置中允许访问。'
          : name === 'NotFoundError' ? '未找到麦克风，请连接设备后重试。'
            : '无法启动麦克风，请检查设备和浏览器设置。');
        transition('idle');
      }
    }
  }

  const stop = () => { if (recorder.current?.state === 'recording') recorder.current.stop(); };
  return { status, seconds, error, pending, start, stop, retry: () => void retry.current?.() };
}
