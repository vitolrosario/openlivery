"use client";
// Fork: booking. The appointments screen, shared by the agency's client page and
// the client's portal: both point it at their own API base.
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight, Clock, LoaderCircle, Pencil, Plus, Save, Settings2, Trash2, X } from "lucide-react";
import { Alert, EmptyState, Modal } from "@/components/ui";
import { SectionTabs } from "@/components/section-tabs";
import { useToast } from "@/components/toast";
import { api, messageFrom } from "@/lib/api";
import { useBookingT, type BookingT } from "@/lib/booking/i18n";
import { CURRENCIES } from "@/components/products/types";
import { STEPS, type Appointment, type BookingService, type BookingSettings, type Closure, type HoursRange } from "./types";
import styles from "./booking.module.css";

type View = "agenda" | "services" | "hours" | "settings";

// --- Calendar dates as YYYY-MM-DD strings, so no browser timezone sneaks in.
function todayIn(tz: string): string {
  try { return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()); }
  catch { return new Date().toISOString().slice(0, 10); }
}
function addDays(day: string, n: number): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
/** 0 = Monday, like the API. */
function weekdayOf(day: string): number { return (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7; }
function mondayOf(day: string): string { return addDays(day, -weekdayOf(day)); }
function dayLabel(day: string, lang: string): string {
  return new Date(`${day}T12:00:00Z`).toLocaleDateString(lang === "es" ? "es" : "en", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
}

export function BookingManager({ base, canManage }: { base: string; canManage: boolean }) {
  const { t, lang } = useBookingT();
  const [view, setView] = useState<View>("agenda");
  const [settings, setSettings] = useState<BookingSettings | null>(null);
  const [services, setServices] = useState<BookingService[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [s, list] = await Promise.all([api<BookingSettings>(`${base}/settings`), api<BookingService[]>(`${base}/services`)]);
      setSettings(s); setServices(list);
    } catch (err) { setError(messageFrom(err)); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const tabs = [
    { id: "agenda" as const, label: t("viewAgenda"), icon: CalendarDays },
    ...(canManage ? [
      { id: "services" as const, label: t("viewServices"), icon: Clock, badge: services.length },
      { id: "hours" as const, label: t("viewHours"), icon: CalendarDays },
      { id: "settings" as const, label: t("viewSettings"), icon: Settings2 },
    ] : []),
  ];

  return <section className="form-section">
    <div className="section-copy">
      <h2>{t("title")}</h2><p>{t("copy")}</p>
      {settings && <p className="field-help">{settings.timezone === "UTC" ? t("timezoneUtc") : t("timezoneNote", { tz: settings.timezone })}</p>}
      {!canManage && <p className="field-help">{t("readOnly")}</p>}
    </div>
    <div className="form-fields">
      {error && <Alert>{error}</Alert>}
      {!settings ? <p className="field-help"><LoaderCircle className="spin" size={14} /></p> : <>
        {tabs.length > 1 && <SectionTabs<View> tabs={tabs} value={view} onChange={setView} />}
        {view === "agenda" && <Agenda base={base} settings={settings} services={services} t={t} lang={lang} />}
        {view === "services" && canManage && <Services base={base} services={services} onChange={load} t={t} />}
        {view === "hours" && canManage && <Hours base={base} t={t} lang={lang} />}
        {view === "settings" && canManage && <SettingsForm base={base} settings={settings} onSaved={setSettings} t={t} />}
      </>}
    </div>
  </section>;
}

// --- Agenda ---------------------------------------------------------------------------

function Agenda({ base, settings, services, t, lang }: { base: string; settings: BookingSettings; services: BookingService[]; t: BookingT; lang: string }) {
  const toast = useToast();
  const today = todayIn(settings.timezone);
  const [week, setWeek] = useState(() => mondayOf(today));
  const [items, setItems] = useState<Appointment[] | null>(null);
  const [showCancelled, setShowCancelled] = useState(false);
  const [creating, setCreating] = useState(false);
  const [cancelling, setCancelling] = useState<Appointment | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams({ from: week, to: addDays(week, 6), include_cancelled: String(showCancelled) });
      setItems(await api<Appointment[]>(`${base}/appointments?${params}`));
    } catch (err) { setError(messageFrom(err)); }
  }, [base, week, showCancelled]);
  useEffect(() => { load(); }, [load]);

  const days = useMemo(() => Array.from({ length: 7 }, (_, i) => addDays(week, i)), [week]);

  async function cancel(item: Appointment) {
    try {
      await api(`${base}/appointments/${item.id}`, { method: "PATCH", body: JSON.stringify({ status: "cancelled" }) });
      setCancelling(null); toast.success(t("cancelled")); load();
    } catch (err) { setError(messageFrom(err)); }
  }

  const sourceLabel = (s: Appointment["source"]) => (s === "agent" ? t("sourceAgent") : s === "portal" ? t("sourcePortal") : t("sourceAgency"));

  return <div className={styles.stack}>
    <div className={styles.toolbar}>
      <button type="button" className="icon-button" title={t("prevWeek")} aria-label={t("prevWeek")} onClick={() => setWeek(addDays(week, -7))}><ChevronLeft size={16} /></button>
      <button type="button" className="button secondary small" onClick={() => setWeek(mondayOf(today))}>{t("thisWeek")}</button>
      <button type="button" className="icon-button" title={t("nextWeek")} aria-label={t("nextWeek")} onClick={() => setWeek(addDays(week, 7))}><ChevronRight size={16} /></button>
      <strong className={styles.range}>{dayLabel(week, lang)} – {dayLabel(addDays(week, 6), lang)}</strong>
      <label className={styles.check}><input type="checkbox" checked={showCancelled} onChange={(e) => setShowCancelled(e.target.checked)} /> {t("showCancelled")}</label>
      {services.some((s) => s.active) && <button type="button" className="button primary" onClick={() => setCreating(true)}><Plus size={15} /> {t("newAppointment")}</button>}
    </div>
    {error && <Alert>{error}</Alert>}
    {items === null ? <p className="field-help"><LoaderCircle className="spin" size={14} /></p> : days.map((day) => {
      const list = items.filter((a) => a.start_local.slice(0, 10) === day);
      return <div key={day} className={`${styles.day}${day === today ? ` ${styles.today}` : ""}`}>
        <h4>{dayLabel(day, lang)}</h4>
        {!list.length ? <small className="muted">{t("noAppointments")}</small> : list.map((a) => <div key={a.id} className={`${styles.appointment}${a.status === "cancelled" ? ` ${styles.cancelledRow}` : ""}`}>
          <span className={styles.time}>{a.start_local.slice(11)}–{a.end_local.slice(11)}</span>
          <div className={styles.info}>
            <strong>{a.customer_name} · {a.service_name}</strong>
            <small>{[a.customer_phone, t("reference", { code: a.reference }), sourceLabel(a.source), a.status === "cancelled" ? t("statusCancelled") : ""].filter(Boolean).join(" · ")}</small>
            {a.notes && <small>{a.notes}</small>}
          </div>
          {a.status === "confirmed" && <button type="button" className="icon-button danger" title={t("cancelAppointment")} aria-label={t("cancelAppointment")} onClick={() => setCancelling(a)}><X size={15} /></button>}
        </div>)}
      </div>;
    })}
    {creating && <NewAppointment base={base} services={services.filter((s) => s.active)} today={today} t={t} onClose={() => setCreating(false)} onBooked={(a) => { setCreating(false); toast.success(t("booked")); setWeek(mondayOf(a.start_local.slice(0, 10))); load(); }} />}
    <Modal open={!!cancelling} title={t("cancelAppointment")} onClose={() => setCancelling(null)}>
      <div className="modal-form">
        <p className="modal-copy">{cancelling ? t("cancelConfirm", { name: cancelling.customer_name, when: `${dayLabel(cancelling.start_local.slice(0, 10), lang)} ${cancelling.start_local.slice(11)}` }) : ""}</p>
        <div className="modal-actions"><button type="button" className="button" onClick={() => setCancelling(null)}>{t("keep")}</button><button type="button" className="button danger" onClick={() => cancelling && cancel(cancelling)}>{t("cancelAppointment")}</button></div>
      </div>
    </Modal>
  </div>;
}

function NewAppointment({ base, services, today, t, onClose, onBooked }: { base: string; services: BookingService[]; today: string; t: BookingT; onClose: () => void; onBooked: (a: Appointment) => void }) {
  const [serviceId, setServiceId] = useState(services[0]?.id ?? "");
  const [day, setDay] = useState(today);
  const [time, setTime] = useState("");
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
      .then((r) => { if (live) { setTimes(r.times); setTime((current) => (current && r.times.includes(current) ? current : r.times[0] ?? "")); } })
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
        <label>{t("time")}<input type="time" value={time} onChange={(e) => setTime(e.target.value)} required list="booking-free-times" /></label>
      </div>
      <datalist id="booking-free-times">{(times ?? []).map((x) => <option key={x} value={x} />)}</datalist>
      {times && <div className={styles.chips}>{times.length ? times.map((x) => <button type="button" key={x} className={x === time ? styles.chipOn : styles.chip} onClick={() => setTime(x)}>{x}</button>) : <small className="muted">{t("noTimes")}</small>}</div>}
      <span className="field-help">{t("timeHint")}</span>
      <div className={styles.grid2}>
        <label>{t("customerName")}<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={180} /></label>
        <label>{t("customerPhone")}<input value={phone} onChange={(e) => setPhone(e.target.value)} maxLength={40} inputMode="tel" /></label>
      </div>
      <label>{t("notes")}<textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={1000} /></label>
      {error && <Alert>{error}</Alert>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t("cancel")}</button><button className="button primary" disabled={busy || !time}>{busy ? <LoaderCircle className="spin" size={16} /> : <><Save size={15} /> {t("save")}</>}</button></div>
    </form>
  </Modal>;
}

// --- Services ---------------------------------------------------------------------------

type ServiceDraft = { name: string; description: string; duration_minutes: string; price: string; currency: string; active: boolean };

function Services({ base, services, onChange, t }: { base: string; services: BookingService[]; onChange: () => void; t: BookingT }) {
  const [editing, setEditing] = useState<BookingService | "new" | null>(null);
  const [deleting, setDeleting] = useState<BookingService | null>(null);
  const [error, setError] = useState("");

  async function remove(service: BookingService) {
    try { await api(`${base}/services/${service.id}`, { method: "DELETE" }); setDeleting(null); onChange(); }
    catch (err) { setError(messageFrom(err)); }
  }

  return <div className={styles.stack}>
    {error && <Alert>{error}</Alert>}
    {!services.length ? <EmptyState icon={<Clock />} title={t("servicesEmpty")} description={t("servicesEmptyHint")} /> : services.map((s) => <div key={s.id} className={`${styles.appointment}${s.active ? "" : ` ${styles.cancelledRow}`}`}>
      <span className={styles.time}>{t("minutes", { count: s.duration_minutes })}</span>
      <div className={styles.info}><strong>{s.name}</strong><small>{[s.price !== null ? `${Number(s.price).toLocaleString(undefined, { minimumFractionDigits: 2 })} ${s.currency ?? ""}` : "", s.active ? "" : t("inactive"), s.description].filter(Boolean).join(" · ")}</small></div>
      <button type="button" className="icon-button" title={t("editService")} aria-label={t("editService")} onClick={() => setEditing(s)}><Pencil size={15} /></button>
      <button type="button" className="icon-button danger" title={t("delete")} aria-label={t("delete")} onClick={() => setDeleting(s)}><Trash2 size={15} /></button>
    </div>)}
    <button type="button" className="button primary align-start" onClick={() => setEditing("new")}><Plus size={15} /> {t("newService")}</button>
    {editing && <ServiceEditor base={base} service={editing === "new" ? null : editing} t={t} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); onChange(); }} />}
    <Modal open={!!deleting} title={t("delete")} onClose={() => setDeleting(null)}>
      <div className="modal-form"><p className="modal-copy">{deleting ? t("deleteService", { name: deleting.name }) : ""}</p>
        <div className="modal-actions"><button type="button" className="button" onClick={() => setDeleting(null)}>{t("cancel")}</button><button type="button" className="button danger" onClick={() => deleting && remove(deleting)}><Trash2 size={15} /> {t("delete")}</button></div></div>
    </Modal>
  </div>;
}

function ServiceEditor({ base, service, t, onClose, onSaved }: { base: string; service: BookingService | null; t: BookingT; onClose: () => void; onSaved: () => void }) {
  const [draft, setDraft] = useState<ServiceDraft>(() => service
    ? { name: service.name, description: service.description, duration_minutes: String(service.duration_minutes), price: service.price === null ? "" : String(Number(service.price)), currency: service.currency ?? "DOP", active: service.active }
    : { name: "", description: "", duration_minutes: "30", price: "", currency: "DOP", active: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = <K extends keyof ServiceDraft>(key: K, value: ServiceDraft[K]) => setDraft((d) => ({ ...d, [key]: value }));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError("");
    const hasPrice = draft.price.trim() !== "";
    const body = { name: draft.name.trim(), description: draft.description.trim(), duration_minutes: Number(draft.duration_minutes), price: hasPrice ? draft.price.trim() : null, currency: hasPrice ? draft.currency : null, active: draft.active };
    try {
      await api(service ? `${base}/services/${service.id}` : `${base}/services`, { method: service ? "PATCH" : "POST", body: JSON.stringify(body) });
      onSaved();
    } catch (err) { setError(messageFrom(err)); } finally { setBusy(false); }
  }

  return <Modal open title={service ? t("editService") : t("newService")} onClose={onClose}>
    <form className="modal-form" onSubmit={save}>
      <label>{t("serviceName")}<input value={draft.name} onChange={(e) => set("name", e.target.value)} required maxLength={120} autoFocus /></label>
      <label>{t("serviceDescription")}<textarea rows={2} value={draft.description} onChange={(e) => set("description", e.target.value)} maxLength={2000} /></label>
      <div className={styles.grid3}>
        <label>{t("duration")}<input type="number" min={5} max={720} step={5} value={draft.duration_minutes} onChange={(e) => set("duration_minutes", e.target.value)} required /></label>
        <label>{t("price")}<input type="number" min="0" step="0.01" value={draft.price} onChange={(e) => set("price", e.target.value)} /></label>
        <label>{t("currency")}<select value={draft.currency} onChange={(e) => set("currency", e.target.value)}>{(CURRENCIES.includes(draft.currency) ? CURRENCIES : [draft.currency, ...CURRENCIES]).map((c) => <option key={c} value={c}>{c}</option>)}</select></label>
      </div>
      <label className="switch-row"><span><strong>{t("activeService")}</strong><small>{t("activeServiceHint")}</small></span><input type="checkbox" checked={draft.active} onChange={(e) => set("active", e.target.checked)} /></label>
      {error && <Alert>{error}</Alert>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t("cancel")}</button><button className="button primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <><Save size={15} /> {t("save")}</>}</button></div>
    </form>
  </Modal>;
}

// --- Hours and closed days ------------------------------------------------------------

function Hours({ base, t, lang }: { base: string; t: BookingT; lang: string }) {
  const toast = useToast();
  const names = t("weekdays").split(",");
  const [ranges, setRanges] = useState<HoursRange[] | null>(null);
  const [closures, setClosures] = useState<Closure[]>([]);
  const [newDay, setNewDay] = useState("");
  const [newNote, setNewNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [h, c] = await Promise.all([api<{ ranges: HoursRange[] }>(`${base}/hours`), api<Closure[]>(`${base}/closures`)]);
      setRanges(h.ranges); setClosures(c);
    } catch (err) { setError(messageFrom(err)); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const update = (index: number, patch: Partial<HoursRange>) => setRanges((list) => (list ?? []).map((r, i) => (i === index ? { ...r, ...patch } : r)));

  async function save() {
    setBusy(true); setError("");
    try { setRanges((await api<{ ranges: HoursRange[] }>(`${base}/hours`, { method: "PUT", body: JSON.stringify({ ranges }) })).ranges); toast.success(t("saved")); }
    catch (err) { setError(messageFrom(err)); } finally { setBusy(false); }
  }

  async function addClosure(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try { await api(`${base}/closures`, { method: "POST", body: JSON.stringify({ day: newDay, note: newNote }) }); setNewDay(""); setNewNote(""); load(); }
    catch (err) { setError(messageFrom(err)); }
  }

  async function removeClosure(id: string) {
    try { await api(`${base}/closures/${id}`, { method: "DELETE" }); load(); } catch (err) { setError(messageFrom(err)); }
  }

  if (!ranges) return <p className="field-help"><LoaderCircle className="spin" size={14} /></p>;
  return <div className={styles.stack}>
    <p className="field-help">{t("hoursCopy")}</p>
    {error && <Alert>{error}</Alert>}
    {names.map((label, weekday) => {
      const own = ranges.map((r, i) => ({ r, i })).filter(({ r }) => r.weekday === weekday);
      return <div key={weekday} className={styles.hoursRow}>
        <strong>{label}</strong>
        <div className={styles.ranges}>
          {!own.length && <small className="muted">{t("closed")}</small>}
          {own.map(({ r, i }) => <span key={i} className={styles.rangeItem}>
            <input type="time" value={r.start_time} onChange={(e) => update(i, { start_time: e.target.value })} aria-label={label} />
            –<input type="time" value={r.end_time} onChange={(e) => update(i, { end_time: e.target.value })} aria-label={label} />
            <button type="button" className="icon-button" title={t("removeRange")} aria-label={t("removeRange")} onClick={() => setRanges(ranges.filter((_, j) => j !== i))}><X size={14} /></button>
          </span>)}
          {own.length < 4 && <button type="button" className="text-button" onClick={() => setRanges([...ranges, { weekday, start_time: own.length ? "14:00" : "09:00", end_time: own.length ? "18:00" : "17:00" }])}><Plus size={13} /> {t("addRange")}</button>}
        </div>
      </div>;
    })}
    <button type="button" className="button primary align-start" onClick={save} disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <Save size={15} />} {t("saveHours")}</button>
    <h4>{t("closuresTitle")}</h4>
    <p className="field-help">{t("closuresCopy")}</p>
    {!closures.length && <small className="muted">{t("noClosures")}</small>}
    {closures.map((c) => <div key={c.id} className={styles.appointment}><div className={styles.info}><strong>{dayLabel(c.day, lang)}</strong>{c.note && <small>{c.note}</small>}</div><button type="button" className="icon-button danger" title={t("delete")} aria-label={t("delete")} onClick={() => removeClosure(c.id)}><Trash2 size={15} /></button></div>)}
    <form className={styles.toolbar} onSubmit={addClosure}>
      <input type="date" value={newDay} onChange={(e) => setNewDay(e.target.value)} required aria-label={t("date")} />
      <input value={newNote} onChange={(e) => setNewNote(e.target.value)} maxLength={120} placeholder={t("closureNote")} aria-label={t("closureNote")} />
      <button className="button secondary">{t("addClosure")}</button>
    </form>
  </div>;
}

// --- Settings ----------------------------------------------------------------------------

function SettingsForm({ base, settings, onSaved, t }: { base: string; settings: BookingSettings; onSaved: (s: BookingSettings) => void; t: BookingT }) {
  const toast = useToast();
  const [draft, setDraft] = useState(settings);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const num = (key: keyof BookingSettings) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setDraft((d) => ({ ...d, [key]: Number(e.target.value) }));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError("");
    try {
      const { slot_step_minutes, min_notice_minutes, max_days_ahead, capacity } = draft;
      onSaved(await api<BookingSettings>(`${base}/settings`, { method: "PUT", body: JSON.stringify({ slot_step_minutes, min_notice_minutes, max_days_ahead, capacity }) }));
      toast.success(t("saved"));
    } catch (err) { setError(messageFrom(err)); } finally { setBusy(false); }
  }

  return <form className={styles.stack} onSubmit={save}>
    <div className={styles.grid2}>
      <label>{t("slotStep")}<select value={draft.slot_step_minutes} onChange={num("slot_step_minutes")}>{STEPS.map((s) => <option key={s} value={s}>{s}</option>)}</select></label>
      <label>{t("capacity")}<input type="number" min={1} max={50} value={draft.capacity} onChange={num("capacity")} /><span className="field-help">{t("capacityHint")}</span></label>
      <label>{t("minNotice")}<input type="number" min={0} max={43200} step={15} value={draft.min_notice_minutes} onChange={num("min_notice_minutes")} /><span className="field-help">{t("minNoticeHint")}</span></label>
      <label>{t("maxDaysAhead")}<input type="number" min={1} max={365} value={draft.max_days_ahead} onChange={num("max_days_ahead")} /></label>
    </div>
    {error && <Alert>{error}</Alert>}
    <button className="button primary align-start" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <Save size={15} />} {t("saveSettings")}</button>
  </form>;
}
