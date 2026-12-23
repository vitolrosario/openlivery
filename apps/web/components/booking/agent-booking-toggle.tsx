"use client";
// Fork: booking. The agent editor's switch for booking appointments.
import { useEffect, useState } from "react";
import Link from "next/link";
import { CalendarDays } from "lucide-react";
import { useToast } from "@/components/toast";
import { api, messageFrom } from "@/lib/api";
import { useBookingT } from "@/lib/booking/i18n";
import type { BookingService } from "./types";

export function AgentBookingToggle({ agentId, clientId }: { agentId: string; clientId: string }) {
  const { t } = useBookingT();
  const toast = useToast();
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    api<{ booking_enabled: boolean }>(`/agents/${agentId}/booking/settings`).then((s) => setEnabled(s.booking_enabled)).catch(() => setEnabled(null));
    api<BookingService[]>(`/clients/${clientId}/booking/services`).then((items) => setActive(items.filter((s) => s.active).length)).catch(() => setActive(null));
  }, [agentId, clientId]);

  async function change(next: boolean) {
    setEnabled(next);
    try { await api(`/agents/${agentId}/booking/settings`, { method: "PUT", body: JSON.stringify({ booking_enabled: next }) }); }
    catch (err) { setEnabled(!next); toast.error(messageFrom(err)); }
  }

  if (enabled === null) return null;
  return <section className="panel documents-panel">
    <div className="panel-head"><div><h3><CalendarDays size={16} /> {t("tab")}</h3><p>{t("agentToggleHint")}</p></div></div>
    <label className="switch-row"><span><strong>{t("agentToggle")}</strong><small>{active !== null ? t("agentToggleCount", { count: active }) : ""} <Link className="table-link" href={`/clients/${clientId}/booking`}>{t("agentToggleManage")}</Link></small></span><input type="checkbox" checked={enabled} onChange={(e) => change(e.target.checked)} /></label>
  </section>;
}
