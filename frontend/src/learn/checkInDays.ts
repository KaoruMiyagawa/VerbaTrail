const DAY_MS = 86_400_000;

export function studyDay(instant: Date, offsetMinutes: number): string {
  return new Date(instant.getTime() + offsetMinutes * 60_000).toISOString().slice(0, 10);
}

export function summarizeCheckIn(days: string[], today: string) {
  const completed = new Set(days.filter(day => day <= today));
  const checkedIn = completed.has(today);
  let date = Date.parse(today) - (checkedIn ? 0 : DAY_MS);
  let streak = 0;
  while (completed.has(studyDay(new Date(date), 0))) {
    streak++;
    date -= DAY_MS;
  }
  return { total: completed.size, streak, checkedIn };
}

export function shiftCheckInMonth(month: string, delta: number): string {
  const date = new Date(`${month}-01T00:00:00Z`);
  date.setUTCMonth(date.getUTCMonth() + delta);
  return studyDay(date, 0).slice(0, 7);
}

export function monthCalendar(month: string): (string | null)[][] {
  const first = Date.parse(`${month}-01T00:00:00Z`);
  const start = (new Date(first).getUTCDay() + 6) % 7;
  const length = (Date.parse(`${shiftCheckInMonth(month, 1)}-01T00:00:00Z`) - first) / DAY_MS;
  return Array.from({ length: Math.ceil((start + length) / 7) }, (_, row) =>
    Array.from({ length: 7 }, (_, column) => {
      const day = row * 7 + column - start;
      return day >= 0 && day < length ? studyDay(new Date(first + day * DAY_MS), 0) : null;
    }));
}
