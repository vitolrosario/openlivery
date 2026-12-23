// Fork: booking. Calendar dates as YYYY-MM-DD strings and times as HH:MM in the
// business's clock, so the viewer's own timezone never moves an appointment.

export function todayIn(tz: string): string {
  try { return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()); }
  catch { return new Date().toISOString().slice(0, 10); }
}

/** Minutes since midnight now, in the business's clock. */
export function nowMinutesIn(tz: string): number {
  try {
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date());
    const get = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? 0);
    return get("hour") * 60 + get("minute");
  } catch { const d = new Date(); return d.getHours() * 60 + d.getMinutes(); }
}

export function addDays(day: string, n: number): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

export function addMonths(day: string, n: number): string {
  const d = new Date(`${day.slice(0, 7)}-01T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() + n);
  return d.toISOString().slice(0, 10);
}

/** 0 = Monday, like the API. */
export function weekdayOf(day: string): number { return (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7; }
export function mondayOf(day: string): string { return addDays(day, -weekdayOf(day)); }
export function firstOfMonth(day: string): string { return `${day.slice(0, 7)}-01`; }

export function minutesOf(hhmm: string): number { const [h, m] = hhmm.split(":").map(Number); return h * 60 + (m || 0); }
export function hhmm(minutes: number): string {
  const m = Math.max(0, Math.min(24 * 60 - 1, Math.round(minutes)));
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

function locale(lang: string) { return lang === "es" ? "es" : "en"; }
function at(day: string) { return new Date(`${day}T12:00:00Z`); }

export const fmt = {
  long: (day: string, lang: string) => at(day).toLocaleDateString(locale(lang), { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }),
  dayMonth: (day: string, lang: string) => at(day).toLocaleDateString(locale(lang), { day: "numeric", month: "short", timeZone: "UTC" }),
  month: (day: string, lang: string) => at(day).toLocaleDateString(locale(lang), { month: "long", year: "numeric", timeZone: "UTC" }),
  weekdayShort: (day: string, lang: string) => at(day).toLocaleDateString(locale(lang), { weekday: "short", timeZone: "UTC" }),
  dayNumber: (day: string) => String(Number(day.slice(8, 10))),
};
