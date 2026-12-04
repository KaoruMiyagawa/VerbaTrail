import { useEffect, useRef, useState } from 'react';
import { getCheckInDays } from '../api/profile';
import { useApiResource } from '../learning-workspace/useApiResource';
import { listSpeakingTutorials } from './speakingStorage';
import { monthCalendar, shiftCheckInMonth, studyDay, summarizeCheckIn } from './checkInDays';
import { STUDY_LEARNER } from './studyHandoff';

async function loadCheckIn(signal: AbortSignal) {
  const offset = -new Date().getTimezoneOffset();
  const [days, tutorials] = await Promise.all([
    getCheckInDays(STUDY_LEARNER, offset, signal),
    listSpeakingTutorials(STUDY_LEARNER).catch(() => []),
  ]);
  for (const tutorial of tutorials) {
    for (const take of [tutorial.rehearsal, tutorial.transfer?.take]) {
      if (!take?.blob.size) continue;
      const instant = new Date(take.recordedAt);
      if (Number.isFinite(instant.getTime())) days.push(studyDay(instant, offset));
    }
  }
  const today = studyDay(new Date(), offset);
  return { days, ...summarizeCheckIn(days, today) };
}

function localToday() {
  const now = new Date();
  return studyDay(now, -now.getTimezoneOffset());
}

const weekdays = ['一', '二', '三', '四', '五', '六', '日'];
const monthLabel = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'long', timeZone: 'UTC' });

export function StudyCheckIn() {
  const { state, retry } = useApiResource(loadCheckIn);
  const record = state.status === 'idle' ? undefined : state.data;
  const calendar = useRef<HTMLDialogElement>(null);
  const today = localToday();
  const currentMonth = today.slice(0, 7);
  const [month, setMonth] = useState(currentMonth);
  useEffect(() => {
    let timer: number;
    function refreshAtMidnight() {
      const midnight = new Date();
      midnight.setHours(24, 0, 0, 0);
      timer = window.setTimeout(() => {
        void retry();
        refreshAtMidnight();
      }, midnight.getTime() - Date.now());
    }
    refreshAtMidnight();
    const refreshOnFocus = () => void retry();
    window.addEventListener('focus', refreshOnFocus);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('focus', refreshOnFocus);
    };
  }, [retry]);

  const days = new Set(record?.days);
  const status = state.status === 'error' ? '记录暂不可用'
    : record ? (record.checkedIn ? '今日已打卡' : '今日待打卡') : '正在读取';
  return <section className="home-check-in-area" aria-label="学习打卡">
    <button type="button" className="home-check-in" aria-haspopup="dialog" aria-controls="home-check-in-calendar"
      aria-label={record ? `查看打卡月历，累计打卡 ${record.total} 天，连续打卡 ${record.streak} 天，${status}` : '查看打卡月历'}
      onClick={() => {
        setMonth(localToday().slice(0, 7));
        calendar.current?.showModal();
      }}>
      <span className="home-check-in-metrics">
        <span>累计打卡 <span className="home-check-in-count">{record ? <><strong>{record.total}</strong> 天</> : '—'}</span></span>
        <span>连续打卡 <span className="home-check-in-count">{record ? <><strong>{record.streak}</strong> 天</> : '—'}</span></span>
      </span>
      <span className="home-check-in-status">{status}<span aria-hidden="true">›</span></span>
    </button>
    <dialog ref={calendar} id="home-check-in-calendar" className="home-check-in-calendar"
      aria-labelledby="home-check-in-calendar-title" onClick={event => {
        if (event.target === event.currentTarget) event.currentTarget.close();
      }}>
      <div className="home-calendar-content">
        <header className="home-calendar-header">
          <h2 id="home-check-in-calendar-title">打卡月历</h2>
          <button type="button" className="home-calendar-button" onClick={() => calendar.current?.close()}>关闭</button>
        </header>
        <nav className="home-calendar-month" aria-label="翻看月份">
          <button type="button" className="home-calendar-button home-calendar-arrow" aria-label="上个月"
            onClick={() => setMonth(value => shiftCheckInMonth(value, -1))}>‹</button>
          <h3 id="home-check-in-month" aria-live="polite">{monthLabel.format(new Date(`${month}-01T00:00:00Z`))}</h3>
          <button type="button" className="home-calendar-button home-calendar-arrow" aria-label="下个月"
            disabled={month >= currentMonth} onClick={() => setMonth(value => shiftCheckInMonth(value, 1))}>›</button>
        </nav>
        <table aria-labelledby="home-check-in-month">
          <thead><tr>{weekdays.map(day => <th key={day} scope="col" aria-label={`星期${day}`}>{day}</th>)}</tr></thead>
          <tbody>{monthCalendar(month).map((week, row) => <tr key={row}>
            {week.map((day, column) => <td key={column}>{day && <time dateTime={day}
              aria-current={day === today ? 'date' : undefined} data-checked={days.has(day)}
              aria-label={`${day}${days.has(day) ? '，已打卡' : ''}`}>{Number(day.slice(-2))}</time>}</td>)}
          </tr>)}</tbody>
        </table>
        <div className="home-calendar-legend" aria-label="标记说明">
          <span className="home-calendar-key-checked">已打卡</span>
          <span className="home-calendar-key-today">今天</span>
        </div>
        {state.status === 'error' && <p role="alert">暂时无法读取打卡记录。
          <button type="button" className="home-calendar-button" onClick={() => void retry()}>重试</button>
        </p>}
        {!record && state.status !== 'error' && <p role="status">正在读取打卡记录…</p>}
      </div>
    </dialog>
  </section>;
}
