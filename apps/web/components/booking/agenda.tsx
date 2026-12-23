"use client";
// Fork: booking. The agenda: a calendar with month, week, day and list views,
// free times per service on the day view, and the dialogs to book, move and
// cancel appointments. Anyone who can open it can use it; configuration lives
// in the other tabs of BookingManager.
import { FormEvent, useCallback, useEffect, useState } from "react";
import { CalendarClock, ChevronLeft, ChevronRight, LoaderCircle, Plus, Save, X } from "lucide-react";
import { Alert, Modal } from "@/components/ui";
import { useToast } from "@/components/toast";
import { api, messageFrom } from "@/lib/api";
import type { BookingT } from "@/lib/booking/i18n";
import { Calendar, rangeTitle, stepCursor, visibleRange, type CalendarView } from "./calendar";
import { fmt, todayIn } from "./dates";
import type { Appointment, BookingService, BookingSettings, Closure, HoursRange } from "./types";
import styles from "./booking.module.css";

const VIEW_KEY = "openlivery.booking.view";

type Draft = { serviceId?: string; day?: string; time?: string };

export function Agenda({ base, settings, services, t, lang }: { base: string; settings: BookingSettings; services: BookingService[]; t: BookingT; lang: string }) {
  const toast = useToast();
  const today = todayIn(settings.timezone);
  const [view, setViewState] = useState<CalendarView>("week");
  const [cursor, setCursor] = useState(today);
  const [items, setItems] = useState<Appointment[] | null>(null);
  const [hours, setHours] = useState<HoursRange[]>([]);
  const [closures, setClosures] = useState<Closure[]>([]);
  const [showCancelled, setShowCancelled] = useState(false);
  const [drafting, setDrafting] = useState<Draft | null>(null);
  const [open, setOpen] = useState<Appointment | null>(null);
  const [error, setError] = useState("");
  const bookable = services.filter((s) => s.active);

  // The last view sticks per browser, like a calendar app.
  useEffect(() => {
    const saved = typeof window !== "undefined" ? window.localStorage.getItem(VIEW_KEY) : null;
    if (saved === "month" || saved === "week" || saved === "day" || saved === "list") setViewState(saved);
    // A first visit from a phone starts on the list, which reads best on a small screen.
    else if (window.matchMedia("(max-width: 720px)").matches) setViewState("list");
  }, []);
  const setView = (next: CalendarView) => { setViewState(next); try { window.localStorage.setItem(VIEW_KEY, next); } catch { /* storage unavailable */ } };

  useEffect(() => {
    Promise.all([api<{ ranges: HoursRange[] }>(`${base}/hours`), api<Closure[]>(`${base}/closures`)])
      .then(([h, c]) => { setHours(h.ranges); setClosures(c); })
      .catch(() => {});
  }, [base]);

  const [from, to] = visibleRange(view, cursor);
  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams({ from, to, include_cancelled: String(showCancelled) });
      setItems(await api<Appointment[]>(`${base}/appointments?${params}`));
      setError("");
    } catch (err) { setError(messageFrom(err)); }
  }, [base, from, to, showCancelled]);
  useEffect(() => { load(); }, [load]);
  // Bookings arrive from conversations while the screen is open.
  useEffect(() => { const timer = window.setInterval(load, 30000); return () => window.clearInterval(timer); }, [load]);

  const views: { id: CalendarView; label: string }[] = [
    { id: "month", label: t("viewMonth") }, { id: "week", label: t("viewWeek") }, { id: "day", label: t("viewDay") }, { id: "list", label: t("viewList") },
  ];

  return <div className={styles.stack}>
    <div className={styles.calToolbar}>
      <div className={styles.navGroup}>
        <button type="button" className="button secondary small" onClick={() => setCursor(today)}>{t("today")}</button>
        <button type="button" className="icon-button" title={t("previous")} aria-label={t("previous")} onClick={() => setCursor(stepCursor(view, cursor, -1))}><ChevronLeft size={16} /></button>
        <button type="button" className="icon-button" title={t("next")} aria-label={t("next")} onClick={() => setCursor(stepCursor(view, cursor, 1))}><ChevronRight size={16} /></button>
        <strong className={styles.calTitle}>{view === "list" ? `${t("upcoming")} · ${rangeTitle(view, cursor, lang)}` : rangeTitle(view, cursor, lang)}</strong>
      </div>
      <div className={styles.navGroup}>
        <div className={styles.segmented} role="tablist">
          {views.map((v) => <button type="button" role="tab" aria-selected={view === v.id} key={v.id} className={view === v.id ? styles.segOn : ""} onClick={() => setView(v.id)}>{v.label}</button>)}
        </div>
        <label className={styles.check}><input type="checkbox" checked={showCancelled} onChange={(e) => setShowCancelled(e.target.checked)} /> {t("showCancelled")}</label>
        {bookable.length > 0 && <button type="button" className="button primary" onClick={() => setDrafting({ day: view === "day" ? cursor : undefined })}><Plus size={15} /> {t("newAppointment")}</button>}
      </div>
    </div>
    {error && <Alert>{error}</Alert>}
    <div className={view === "day" ? styles.dayLayout : undefined}>
      {items === null ? <p className="field-help"><LoaderCircle className="spin" size={14} /></p>
        : <Calendar view={view} cursor={cursor} timezone={settings.timezone} appointments={items} hours={hours} closures={closures} lang={lang} t={t}
          onOpen={setOpen}
          onPickDay={(day) => { setCursor(day); setView("day"); }}
          onPickTime={bookable.length ? (day, time) => setDrafting({ day, time }) : undefined} />}
      {view === "day" && bookable.length > 0 && <FreeTimes base={base} services={bookable} day={cursor} t={t} lang={lang} refreshKey={items?.length ?? 0} onPick={(serviceId, time) => setDrafting({ serviceId, day: cursor, time })} />}
    </div>
    {drafting && <NewAppointment base={base} services={bookable} today={today} initial={drafting} t={t} onClose={() => setDrafting(null)}
      onBooked={(a) => { setDrafting(null); toast.success(t("booked")); setCursor(a.start_local.slice(0, 10)); load(); }} />}
    {open && <AppointmentDetails base={base} appointment={open} t={t} lang={lang} onClose={() => setOpen(null)} onChanged={(message) => { setOpen(null); toast.success(message); load(); }} />}
  </div>;
}

function FreeTimes({ base, services, day, t, lang, refreshKey, onPick }: { base: string; services: BookingService[]; day: string; t: BookingT; lang: string; refreshKey: number; onPick: (serviceId: string, time: string) => void }) {
  const [serviceId, setServiceId] = useState(services[0]?.id ?? "");
  const [times, setTimes] = useState<string[] | null>(null);
  useEffect(() => {
    if (!serviceId) return;
    let live = true;
    setTimes(null);
    api<{ times: string[] }>(`${base}/availability?${new URLSearchParams({ service_id: serviceId, date: day })}`)
      .then((r) => live && setTimes(r.times)).catch(() => live && setTimes([]));
    return () => { live = false; };
  }, [base, serviceId, day, refreshKey]);
  return <aside className={styles.freePanel}>
    <h4><CalendarClock size={15} /> {t("freeTimesTitle")}</h4>
    <small className="muted">{t("freeTimesCopy")}</small>
    <select value={serviceId} onChange={(e) => setServiceId(e.target.value)} aria-label={t("service")}>{services.map((s) => <option key={s.id} value={s.id}>{s.name} · {t("minutes", { count: s.duration_minutes })}</option>)}</select>
    <small className={styles.freeDay}>{fmt.long(day, lang)}</small>
    {times === null ? <LoaderCircle className="spin" size={14} /> : times.length
      ? <div className={styles.chips}>{times.map((x) => <button type="button" key={x} className={styles.chip} onClick={() => onPick(serviceId, x)}>{x}</button>)}</div>
      : <small className="muted">{t("noTimes")}</small>}
  </aside>;
}

function NewAppointment({ base, services, today, initial, t, onClose, onBooked }: { base: string; services: BookingService[]; today: string; initial: Draft; t: BookingT; onClose: () => void; onBooked: (a: Appointment) => void }) {
  const [serviceId, setServiceId] = useState(initial.serviceId ?? services[0]?.id ?? "");
  const [day, setDay] = useState(initial.day ?? today);
  const [time, setTime] = useState(initial.time ?? "");
  const [times, setTimes] = useState<string[] | null>(null);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!serviceId || !day) return;
    let live = true;
    api<{ times: string[] }>(`${base}/availability?${new URLSearchParams({ service_id: serviceId, date: day })}`)
      // A time picked on the calendar stays even when it is not a free start: staff may book it.
      .then((r) => { if (live) { setTimes(r.times); setTime((current) => current || r.times[0] || ""); } })
      .catch(() => live && setTimes([]));
    return () => { live = false; };
  }, [base, serviceId, day]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError("");
    try {
      onBooked(await api<Appointment>(`${base}/appointments`, { method: "POST", body: JSON.stringify({ service_id: serviceId, start: `${day}T${time}`, customer_name: name.trim(), customer_phone: phone.trim(), notes: notes.trim() }) }));
    } catch (err) { setError(messageFrom(err)); } finally { setBusy(false); }
  }

  return <Modal open title={t("newAppointment")} onClose={onClose}>
    <form className="modal-form" onSubmit={save}>
      <label>{t("service")}<select value={serviceId} onChange={(e) => setServiceId(e.target.value)} required>{services.map((s) => <option key={s.id} value={s.id}>{s.name} · {t("minutes", { count: s.duration_minutes })}</option>)}</select></label>
      <div className={styles.grid2}>
        <label>{t("date")}<input type="date" value={day} onChange={(e) => setDay(e.target.value)} required /></label>
        <label>{t("time")}<input type="time" value={time} onChange={(e) => setTime(e.target.value)} required /></label>
      </div>
      {times && <div className={styles.chips}>{times.length ? times.map((x) => <button type="button" key={x} className={x === time ? styles.chipOn : styles.chip} onClick={() => setTime(x)}>{x}</button>) : <small className="muted">{t("noTimes")}</small>}</div>}
      <span className="field-help">{t("timeHint")}</span>
      <div className={styles.grid2}>
        <label>{t("customerName")}<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={180} autoFocus /></label>
        <label>{t("customerPhone")}<input value={phone} onChange={(e) => setPhone(e.target.value)} maxLength={40} inputMode="tel" /></label>
      </div>
      <label>{t("notes")}<textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={1000} /></label>
      {error && <Alert>{error}</Alert>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t("cancel")}</button><button className="button primary" disabled={busy || !time}>{busy ? <LoaderCircle className="spin" size={16} /> : <><Save size={15} /> {t("save")}</>}</button></div>
    </form>
  </Modal>;
}

function AppointmentDetails({ base, appointment: a, t, lang, onClose, onChanged }: { base: string; appointment: Appointment; t: BookingT; lang: string; onClose: () => void; onChanged: (message: string) => void }) {
  const [day, setDay] = useState(a.start_local.slice(0, 10));
  const [time, setTime] = useState(a.start_local.slice(11));
  const [notes, setNotes] = useState(a.notes);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const editable = a.status === "confirmed";
  const moved = `${day}T${time}` !== a.start_local;
  const source = a.source === "agent" ? t("sourceAgent") : a.source === "portal" ? t("sourcePortal") : t("sourceAgency");

  async function patch(body: object, message: string) {
    setBusy(true); setError("");
    try { await api(`${base}/appointments/${a.id}`, { method: "PATCH", body: JSON.stringify(body) }); onChanged(message); }
    catch (err) { setError(messageFrom(err)); } finally { setBusy(false); }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    patch({ ...(moved ? { start: `${day}T${time}` } : {}), notes: notes.trim() }, moved ? t("rescheduled") : t("saved"));
  }

  return <Modal open title={`${a.customer_name} · ${a.service_name}`} onClose={onClose}>
    <form className="modal-form" onSubmit={save}>
      <dl className={styles.facts}>
        <dt>{t("when")}</dt><dd>{fmt.long(a.start_local.slice(0, 10), lang)}, {a.start_local.slice(11)}–{a.end_local.slice(11)}{a.status === "cancelled" ? ` · ${t("statusCancelled")}` : ""}</dd>
        {a.customer_phone && <><dt>{t("customerPhone")}</dt><dd><a href={`tel:${a.customer_phone}`}>{a.customer_phone}</a></dd></>}
        <dt>{t("bookedBy")}</dt><dd>{source} · {t("reference", { code: a.reference })}</dd>
      </dl>
      {editable && <>
        <strong>{t("reschedule")}</strong>
        <div className={styles.grid2}>
          <label>{t("date")}<input type="date" value={day} onChange={(e) => setDay(e.target.value)} required /></label>
          <label>{t("time")}<input type="time" value={time} onChange={(e) => setTime(e.target.value)} required /></label>
        </div>
      </>}
      <label>{t("notes")}<textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={1000} disabled={!editable} /></label>
      {error && <Alert>{error}</Alert>}
      {confirming && <Alert type="info">{t("cancelConfirm", { name: a.customer_name, when: `${fmt.long(a.start_local.slice(0, 10), lang)} ${a.start_local.slice(11)}` })}</Alert>}
      <div className="modal-actions">
        {editable && (confirming
          ? <><button type="button" className="button" onClick={() => setConfirming(false)}>{t("keep")}</button><button type="button" className="button danger" disabled={busy} onClick={() => patch({ status: "cancelled" }, t("cancelled"))}><X size={15} /> {t("cancelAppointment")}</button></>
          : <button type="button" className="button danger" onClick={() => setConfirming(true)}><X size={15} /> {t("cancelAppointment")}</button>)}
        {editable && !confirming && <button className="button primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <><Save size={15} /> {t("saveChanges")}</>}</button>}
        {!editable && <button type="button" className="button" onClick={onClose}>{t("cancel")}</button>}
      </div>
    </form>
  </Modal>;
}
