// Fork: booking. Shapes of the appointments API (apps/api/app/routers/booking.py).

export type BookingSettings = { slot_step_minutes: number; min_notice_minutes: number; max_days_ahead: number; capacity: number; timezone: string };

export type BookingService = {
  id: string; name: string; description: string; duration_minutes: number;
  /** A decimal string, or null when the service has no price. */
  price: string | null; currency: string | null; active: boolean; position: number;
};

/** weekday: 0 = Monday ... 6 = Sunday; times as HH:MM. */
export type HoursRange = { weekday: number; start_time: string; end_time: string };

export type Closure = { id: string; day: string; note: string };

export type Appointment = {
  id: string; reference: string; service_id: string | null; service_name: string;
  start_at: string; end_at: string;
  /** In the business's clock, YYYY-MM-DDTHH:MM. */
  start_local: string; end_local: string;
  customer_name: string; customer_phone: string; contact_id: string | null; notes: string;
  status: "confirmed" | "cancelled"; source: "agent" | "agency" | "portal"; created_at: string;
};

export const STEPS = [5, 10, 15, 20, 30, 45, 60, 90, 120];
