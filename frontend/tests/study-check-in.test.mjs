import assert from 'node:assert/strict';
import { test } from 'node:test';
import { monthCalendar, shiftCheckInMonth, studyDay, summarizeCheckIn } from '../src/learn/checkInDays.ts';

test('counts distinct days and keeps the streak through yesterday until today ends', () => {
  const days = ['2026-11-29', '2026-12-01', '2026-12-02', '2026-12-02'];
  assert.deepEqual(summarizeCheckIn(days, '2026-12-03'), { total: 3, streak: 2, checkedIn: false });
  assert.deepEqual(summarizeCheckIn(days, '2026-12-04'), { total: 3, streak: 0, checkedIn: false });
  assert.deepEqual(summarizeCheckIn([...days, '2026-12-03'], '2026-12-03'),
    { total: 4, streak: 3, checkedIn: true });
});

test('uses the local day boundary and handles empty records and a year change', () => {
  assert.equal(studyDay(new Date('2026-12-03T16:00:00Z'), 480), '2026-12-04');
  assert.equal(studyDay(new Date('2026-12-03T15:59:59Z'), 480), '2026-12-03');
  assert.deepEqual(summarizeCheckIn(['2026-12-31', '2027-01-02'], '2027-01-01'),
    { total: 1, streak: 1, checkedIn: false });
  assert.deepEqual(summarizeCheckIn([], '2026-12-04'), { total: 0, streak: 0, checkedIn: false });
});

test('moves between historical months across the year boundary', () => {
  assert.equal(shiftCheckInMonth('2027-01', -1), '2026-12');
  assert.equal(shiftCheckInMonth('2026-12', 1), '2027-01');
});

test('aligns dates with Monday-first columns and preserves leap days', () => {
  const rows = monthCalendar('2024-02');
  assert.deepEqual(rows[0], [null, null, null, '2024-02-01', '2024-02-02', '2024-02-03', '2024-02-04']);
  assert.deepEqual(rows.at(-1), ['2024-02-26', '2024-02-27', '2024-02-28', '2024-02-29', null, null, null]);
  assert.equal(monthCalendar('2021-02').length, 4);
});
