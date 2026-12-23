"use client";
// Fork: booking. The agenda as a calendar: month, week, day and list views, in
// the business's clock. Pure presentation: the parent loads appointments for
// the range this reports and decides what a click does.
import { useMemo } from "react";
import type { BookingT } from "@/lib/booking/i18n";
import { addDays, fmt, hhmm, minutesOf, mondayOf, nowMinutesIn, todayIn, weekdayOf, firstOfMonth } from "./dates";
import type { Appointment, Closure, HoursRange } from "./types";
import styles from "./calendar.module.css";

export type CalendarView = "month" | "week" | "day" | "list";

const HOUR_PX = 52;
const LIST_DAYS = 30;

/** The days a view shows around ``cursor``, first and last inclusive. */
export function visibleRange(view: CalendarView, cursor: string): [string, string] {
  if (view === "day") return [cursor, cursor];
  if (view === "week") { const start = mondayOf(cursor); return [start, addDays(start, 6)]; }
  if (view === "list") return [cursor, addDays(cursor, LIST_DAYS - 1)];
  const start = mondayOf(firstOfMonth(cursor));
  return [start, addDays(start, 41)];
}

export function stepCursor(view: CalendarView, cursor: string, direction: 1 | -1): string {
  if (view === "day") return addDays(cursor, direction);
  if (view === "week") return addDays(cursor, 7 * direction);
  if (view === "list") return addDays(cursor, LIST_DAYS * direction);
  const d = new Date(`${firstOfMonth(cursor)}T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() + direction);
  return d.toISOString().slice(0, 10);
}

export function rangeTitle(view: CalendarView, cursor: string, lang: string): string {
  const [from, to] = visibleRange(view, cursor);
  if (view === "month") return fmt.month(cursor, lang);
  if (view === "day") return fmt.long(cursor, lang);
  return `${fmt.dayMonth(from, lang)} – ${fmt.dayMonth(to, lang)}`;
}

type Props = {
  view: CalendarView;
  cursor: string;
  timezone: string;
  appointments: Appointment[];
  hours: HoursRange[];
  closures: Closure[];
  lang: string;
  t: BookingT;
  onOpen: (appointment: Appointment) => void;
  onPickDay: (day: string) => void;
  /** A click on an empty time in the week or day grid. */
  onPickTime?: (day: string, time: string) => void;
};

function byDay(appointments: Appointment[]): Map<string, Appointment[]> {
  const map = new Map<string, Appointment[]>();
  for (const a of appointments) {
    const day = a.start_local.slice(0, 10);
    map.set(day, [...(map.get(day) ?? []), a]);
  }
  for (const list of map.values()) list.sort((x, y) => x.start_local.localeCompare(y.start_local));
  return map;
}

function isClosed(day: string, hours: HoursRange[], closures: Closure[]): boolean {
  return closures.some((c) => c.day === day) || !hours.some((h) => h.weekday === weekdayOf(day));
}

export function Calendar(props: Props) {
  if (props.view === "month") return <MonthView {...props} />;
  if (props.view === "list") return <ListView {...props} />;
  return <TimeGrid {...props} />;
}

// --- Month ----------------------------------------------------------------------------

function MonthView({ cursor, timezone, appointments, hours, closures, lang, t, onOpen, onPickDay }: Props) {
  const [from] = visibleRange("month", cursor);
  const today = todayIn(timezone);
  const month = cursor.slice(0, 7);
  const days = Array.from({ length: 42 }, (_, i) => addDays(from, i));
  const grouped = useMemo(() => byDay(appointments), [appointments]);
  return <div className={styles.month}>
    {days.slice(0, 7).map((day) => <div key={`h${day}`} className={styles.monthHead}>{fmt.weekdayShort(day, lang)}</div>)}
    {days.map((day) => {
      const list = grouped.get(day) ?? [];
      const classes = [styles.monthCell, day.slice(0, 7) !== month && styles.outside, isClosed(day, hours, closures) && styles.closed, day === today && styles.isToday].filter(Boolean).join(" ");
      return <div key={day} className={classes} onClick={() => onPickDay(day)} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onPickDay(day)}>
        <span className={styles.dayNumber}>{fmt.dayNumber(day)}</span>
        {list.slice(0, 3).map((a) => <button type="button" key={a.id} className={`${styles.chip}${a.status === "cancelled" ? ` ${styles.cancelled}` : ""}`}
          onClick={(e) => { e.stopPropagation(); onOpen(a); }} title={`${a.start_local.slice(11)} ${a.customer_name} · ${a.service_name}`}>
          <b>{a.start_local.slice(11)}</b> {a.customer_name}
        </button>)}
        {list.length > 3 && <span className={styles.more}>{t("more", { count: list.length - 3 })}</span>}
      </div>;
    })}
  </div>;
}

// --- Week and day ---------------------------------------------------------------------

type Placed = { appointment: Appointment; top: number; height: number; lane: number; lanes: number };

function place(list: Appointment[], startMin: number): Placed[] {
  const sorted = [...list].sort((a, b) => a.start_local.localeCompare(b.start_local));
  const placed: Placed[] = [];
  let cluster: Placed[] = [];
  let clusterEnd = -1;
  let laneEnds: number[] = [];
  const flush = () => { const lanes = laneEnds.length || 1; cluster.forEach((p) => { p.lanes = lanes; }); cluster = []; laneEnds = []; };
  for (const a of sorted) {
    const s = minutesOf(a.start_local.slice(11));
    // An appointment that runs past midnight is drawn to the end of its day.
    const e = a.end_local.slice(0, 10) === a.start_local.slice(0, 10) ? minutesOf(a.end_local.slice(11)) : 24 * 60;
    if (s >= clusterEnd) flush();
    let lane = laneEnds.findIndex((end) => end <= s);
    if (lane === -1) { lane = laneEnds.length; laneEnds.push(e); } else laneEnds[lane] = e;
    const item = { appointment: a, top: ((s - startMin) / 60) * HOUR_PX, height: Math.max(18, ((e - s) / 60) * HOUR_PX - 2), lane, lanes: 1 };
    cluster.push(item); placed.push(item);
    clusterEnd = Math.max(clusterEnd, e);
  }
  flush();
  return placed;
}

function TimeGrid({ view, cursor, timezone, appointments, hours, closures, lang, onOpen, onPickDay, onPickTime }: Props) {
  const [from, to] = visibleRange(view, cursor);
  const days: string[] = [];
  for (let d = from; d <= to; d = addDays(d, 1)) days.push(d);
  const today = todayIn(timezone);
  const grouped = useMemo(() => byDay(appointments), [appointments]);

  // The hours shown: the open hours of these days, widened to fit every
  // appointment, 08:00-18:00 when nothing says otherwise.
  const { startMin, endMin } = useMemo(() => {
    let lo = Infinity, hi = -Infinity;
    for (const day of days) {
      for (const h of hours.filter((r) => r.weekday === weekdayOf(day))) { lo = Math.min(lo, minutesOf(h.start_time)); hi = Math.max(hi, minutesOf(h.end_time)); }
      for (const a of grouped.get(day) ?? []) { lo = Math.min(lo, minutesOf(a.start_local.slice(11))); hi = Math.max(hi, a.end_local.slice(0, 10) === day ? minutesOf(a.end_local.slice(11)) : 24 * 60); }
    }
    if (!Number.isFinite(lo)) { lo = 8 * 60; hi = 18 * 60; }
    return { startMin: Math.floor(lo / 60) * 60, endMin: Math.min(24 * 60, Math.ceil(hi / 60) * 60) };
  }, [hours, grouped, from, to]);
  const height = ((endMin - startMin) / 60) * HOUR_PX;
  const marks = Array.from({ length: (endMin - startMin) / 60 }, (_, i) => startMin + i * 60);
  const nowMin = nowMinutesIn(timezone);

  function clickGrid(day: string, event: React.MouseEvent<HTMLDivElement>) {
    if (!onPickTime) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const minutes = startMin + ((event.clientY - rect.top) / HOUR_PX) * 60;
    onPickTime(day, hhmm(Math.floor(minutes / 30) * 30));
  }

  return <div className={styles.grid} style={{ "--cols": days.length } as React.CSSProperties}>
    <div className={styles.corner} />
    {days.map((day) => <button type="button" key={`h${day}`} className={`${styles.colHead}${day === today ? ` ${styles.headToday}` : ""}`} onClick={() => onPickDay(day)}>
      <small>{fmt.weekdayShort(day, lang)}</small><strong>{fmt.dayNumber(day)}</strong>
    </button>)}
    <div className={styles.gutter} style={{ height }}>{marks.map((m) => <span key={m} style={{ top: ((m - startMin) / 60) * HOUR_PX }}>{hhmm(m)}</span>)}</div>
    {days.map((day) => {
      const closed = closures.some((c) => c.day === day);
      const open = closed ? [] : hours.filter((r) => r.weekday === weekdayOf(day));
      return <div key={day} className={`${styles.column}${closed || !open.length ? ` ${styles.closedColumn}` : ""}`} style={{ height }} onClick={(e) => clickGrid(day, e)}>
        {marks.map((m) => <div key={m} className={styles.hourLine} style={{ top: ((m - startMin) / 60) * HOUR_PX }} />)}
        {open.map((r, i) => <div key={i} className={styles.openBand} style={{ top: ((minutesOf(r.start_time) - startMin) / 60) * HOUR_PX, height: ((minutesOf(r.end_time) - minutesOf(r.start_time)) / 60) * HOUR_PX }} />)}
        {day === today && nowMin >= startMin && nowMin <= endMin && <div className={styles.nowLine} style={{ top: ((nowMin - startMin) / 60) * HOUR_PX }} />}
        {place(grouped.get(day) ?? [], startMin).map(({ appointment: a, top, height: h, lane, lanes }) => <button type="button" key={a.id}
          className={`${styles.event}${a.status === "cancelled" ? ` ${styles.cancelled}` : ""}`}
          style={{ top, height: h, left: `calc(${(lane / lanes) * 100}% + 2px)`, width: `calc(${100 / lanes}% - 4px)` }}
          onClick={(e) => { e.stopPropagation(); onOpen(a); }} title={`${a.start_local.slice(11)}–${a.end_local.slice(11)} ${a.customer_name} · ${a.service_name}`}>
          <span><b>{a.start_local.slice(11)}</b> {a.customer_name}</span><small>{a.service_name}</small>
        </button>)}
      </div>;
    })}
  </div>;
}

// --- List ------------------------------------------------------------------------------

function ListView({ appointments, lang, t, onOpen, onPickDay }: Props) {
  const grouped = useMemo(() => [...byDay(appointments).entries()].sort(([a], [b]) => a.localeCompare(b)), [appointments]);
  if (!grouped.length) return <p className="muted">{t("listEmpty")}</p>;
  return <div className={styles.list}>
    {grouped.map(([day, list]) => <div key={day} className={styles.listDay}>
      <button type="button" className={styles.listDayHead} onClick={() => onPickDay(day)}>{fmt.long(day, lang)}</button>
      {list.map((a) => <button type="button" key={a.id} className={`${styles.listRow}${a.status === "cancelled" ? ` ${styles.cancelled}` : ""}`} onClick={() => onOpen(a)}>
        <span className={styles.listTime}>{a.start_local.slice(11)}–{a.end_local.slice(11)}</span>
        <span className={styles.listInfo}><strong>{a.customer_name}</strong><small>{[a.service_name, a.customer_phone, t("reference", { code: a.reference })].filter(Boolean).join(" · ")}</small></span>
      </button>)}
    </div>)}
  </div>;
}
