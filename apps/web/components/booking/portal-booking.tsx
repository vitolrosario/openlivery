"use client";
// Fork: booking. The portal's Citas entry: a menu link and the view behind it,
// for everyone signed in. The portal page renders these at three marked points
// (menu, header title, body), so its own markup stays as upstream wrote it.
import { CalendarDays } from "lucide-react";
import { useBookingT } from "@/lib/booking/i18n";
import { BookingManager } from "./booking-manager";

function Nav({ active, onOpen }: { active: boolean; onOpen: () => void }) {
  const { t } = useBookingT();
  return <a className={active ? "active" : ""} onClick={onOpen} title={t("tab")}><CalendarDays size={18} /> <span>{t("tab")}</span></a>;
}

function Title() {
  const { t } = useBookingT();
  return <>{t("title")}</>;
}

export const PortalBookingNav = Object.assign(Nav, { Title });

/** Anyone signed in works the agenda; ``booking.manage`` adds services, hours and settings. */
export function PortalBookingView({ slug, can }: { slug: string; can: (key: string) => boolean }) {
  return <div className="portal-settings"><BookingManager base={`/portal/${slug}/booking`} canManage={can("booking.manage")} hideTitle /></div>;
}
