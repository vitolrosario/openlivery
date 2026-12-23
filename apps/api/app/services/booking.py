"""Fork: appointments, independent of HTTP.

Every function takes the ``client_id`` it acts for and filters by it; the
routers establish who may act for which client (agency ownership, portal
session), exactly as with the product catalog.

Availability is computed, never stored: the open ranges of the day, sliced
every ``slot_step_minutes``, minus what is too soon, too far ahead, on a
closed day, or already taken by ``capacity`` overlapping appointments.
"""

import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Client, Contact, now_utc
from ..models_booking import AgentBookingSettings, Appointment, BookingClosure, BookingHours, BookingService, BookingSettings
from .contacts import normalize_phone

MAX_SERVICES_PER_CLIENT = 100
MAX_RANGES_PER_DAY = 4
MIN_DURATION, MAX_DURATION = 5, 12 * 60
STEPS = (5, 10, 15, 20, 30, 45, 60, 90, 120)
MAX_NOTICE_MINUTES = 30 * 24 * 60
MAX_DAYS_AHEAD = 365
MAX_CAPACITY = 50
MAX_NAME_CHARS = 120
MAX_CUSTOMER_NAME_CHARS = 180
MAX_NOTES_CHARS = 1000
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
# No 0/O or 1/I/L, so a code read over the phone is not misheard.
_REFERENCE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

DEFAULTS = {"slot_step_minutes": 30, "min_notice_minutes": 60, "max_days_ahead": 30, "capacity": 1}


@dataclass
class BookingError(Exception):
    """Why a change was refused; the router turns it into an HTTP status."""

    status_code: int
    detail: str


# --- Clock --------------------------------------------------------------------


def client_zone(db: Session, client_id: uuid.UUID) -> ZoneInfo:
    name = (db.scalar(select(Client.timezone).where(Client.id == client_id)) or "UTC").strip() or "UTC"
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


# --- Settings -----------------------------------------------------------------


def get_settings(db: Session, client_id: uuid.UUID) -> dict:
    row = db.get(BookingSettings, client_id)
    values = {key: getattr(row, key) for key in DEFAULTS} if row else dict(DEFAULTS)
    values["timezone"] = client_zone(db, client_id).key
    return values


def set_settings(db: Session, client_id: uuid.UUID, fields: dict) -> dict:
    checks = {
        "slot_step_minutes": lambda v: v in STEPS,
        "min_notice_minutes": lambda v: 0 <= v <= MAX_NOTICE_MINUTES,
        "max_days_ahead": lambda v: 1 <= v <= MAX_DAYS_AHEAD,
        "capacity": lambda v: 1 <= v <= MAX_CAPACITY,
    }
    row = db.get(BookingSettings, client_id)
    if row is None:
        row = BookingSettings(client_id=client_id, **DEFAULTS)
        db.add(row)
    for key, check in checks.items():
        if key in fields and fields[key] is not None:
            value = fields[key]
            if isinstance(value, bool) or not isinstance(value, int) or not check(value):
                raise BookingError(422, f"Invalid value for {key}")
            setattr(row, key, value)
    row.updated_at = now_utc()
    db.commit()
    return get_settings(db, client_id)


def agent_booking_enabled(db: Session, agent_id: uuid.UUID) -> bool:
    row = db.get(AgentBookingSettings, agent_id)
    return row.booking_enabled if row else True


def set_agent_booking_enabled(db: Session, agent_id: uuid.UUID, enabled: bool) -> bool:
    row = db.get(AgentBookingSettings, agent_id)
    if row is None:
        db.add(AgentBookingSettings(agent_id=agent_id, booking_enabled=enabled))
    else:
        row.booking_enabled = enabled
        row.updated_at = now_utc()
    db.commit()
    return enabled


# --- Services -------------------------------------------------------------------


def _clean_service(fields: dict, partial: bool) -> dict:
    out: dict = {}
    if "name" in fields or not partial:
        name = " ".join(str(fields.get("name") or "").split())
        if not name or len(name) > MAX_NAME_CHARS:
            raise BookingError(422, f"The service needs a name of at most {MAX_NAME_CHARS} characters")
        out["name"] = name
    if "description" in fields:
        out["description"] = str(fields.get("description") or "").strip()[:2000]
    if "duration_minutes" in fields or not partial:
        duration = fields.get("duration_minutes")
        if isinstance(duration, bool) or not isinstance(duration, int) or not MIN_DURATION <= duration <= MAX_DURATION:
            raise BookingError(422, f"The duration must be between {MIN_DURATION} and {MAX_DURATION} minutes")
        out["duration_minutes"] = duration
    if "price" in fields:
        price = fields.get("price")
        if price is None or price == "":
            out["price"] = None
        else:
            try:
                value = Decimal(str(price)).quantize(Decimal("0.01"))
            except (InvalidOperation, ValueError) as exc:
                raise BookingError(422, "The price must be a number") from exc
            if value < 0:
                raise BookingError(422, "The price must be zero or more")
            out["price"] = value
    if "currency" in fields:
        currency = (fields.get("currency") or "").strip().upper() or None
        if currency and not _CURRENCY_RE.match(currency):
            raise BookingError(422, "The currency must be a 3-letter ISO code, such as DOP or USD")
        out["currency"] = currency
    if "active" in fields and fields["active"] is not None:
        out["active"] = bool(fields["active"])
    return out


def list_services(db: Session, client_id: uuid.UUID, *, active_only: bool = False) -> list[BookingService]:
    query = select(BookingService).where(BookingService.client_id == client_id)
    if active_only:
        query = query.where(BookingService.active.is_(True))
    return list(db.scalars(query.order_by(BookingService.position, BookingService.created_at)).all())


def get_service(db: Session, client_id: uuid.UUID, service_id: uuid.UUID) -> BookingService:
    service = db.scalar(select(BookingService).where(BookingService.id == service_id, BookingService.client_id == client_id))
    if not service:
        raise BookingError(404, "Service not found")
    return service


def create_service(db: Session, client_id: uuid.UUID, fields: dict) -> BookingService:
    count = db.scalar(select(func.count()).select_from(BookingService).where(BookingService.client_id == client_id)) or 0
    if count >= MAX_SERVICES_PER_CLIENT:
        raise BookingError(409, f"This business already has {MAX_SERVICES_PER_CLIENT} services, the maximum")
    service = BookingService(client_id=client_id, position=count, **_clean_service(fields, partial=False))
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


def update_service(db: Session, client_id: uuid.UUID, service_id: uuid.UUID, fields: dict) -> BookingService:
    service = get_service(db, client_id, service_id)
    for key, value in _clean_service(fields, partial=True).items():
        setattr(service, key, value)
    service.updated_at = now_utc()
    db.commit()
    db.refresh(service)
    return service


def delete_service(db: Session, client_id: uuid.UUID, service_id: uuid.UUID) -> None:
    """Appointments already taken keep the service's name and stay put."""
    db.delete(get_service(db, client_id, service_id))
    db.commit()


# --- Hours and closed days ------------------------------------------------------------


def _parse_time(value) -> time:
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    try:
        return time.fromisoformat(str(value)).replace(second=0, microsecond=0)
    except ValueError as exc:
        raise BookingError(422, f"'{value}' is not a time like 09:00") from exc


def get_hours(db: Session, client_id: uuid.UUID) -> list[BookingHours]:
    return list(
        db.scalars(
            select(BookingHours).where(BookingHours.client_id == client_id).order_by(BookingHours.weekday, BookingHours.start_time)
        ).all()
    )


def set_hours(db: Session, client_id: uuid.UUID, ranges: list[dict]) -> list[BookingHours]:
    """Replace the whole week. Ranges of one day may not overlap."""
    parsed: list[tuple[int, time, time]] = []
    for item in ranges:
        weekday = item.get("weekday")
        if isinstance(weekday, bool) or not isinstance(weekday, int) or not 0 <= weekday <= 6:
            raise BookingError(422, "weekday goes from 0 (Monday) to 6 (Sunday)")
        start, end = _parse_time(item.get("start_time")), _parse_time(item.get("end_time"))
        if end <= start:
            raise BookingError(422, "Each range must end after it starts")
        parsed.append((weekday, start, end))
    for weekday in range(7):
        day = sorted((s, e) for d, s, e in parsed if d == weekday)
        if len(day) > MAX_RANGES_PER_DAY:
            raise BookingError(422, f"A day can have at most {MAX_RANGES_PER_DAY} ranges")
        if any(day[i][1] > day[i + 1][0] for i in range(len(day) - 1)):
            raise BookingError(422, "The ranges of a day cannot overlap")
    for row in get_hours(db, client_id):
        db.delete(row)
    db.flush()
    for weekday, start, end in parsed:
        db.add(BookingHours(client_id=client_id, weekday=weekday, start_time=start, end_time=end))
    db.commit()
    return get_hours(db, client_id)


def list_closures(db: Session, client_id: uuid.UUID) -> list[BookingClosure]:
    return list(db.scalars(select(BookingClosure).where(BookingClosure.client_id == client_id).order_by(BookingClosure.day)).all())


def add_closure(db: Session, client_id: uuid.UUID, day: date, note: str = "") -> BookingClosure:
    if db.scalar(select(BookingClosure.id).where(BookingClosure.client_id == client_id, BookingClosure.day == day)):
        raise BookingError(409, "That day is already closed")
    closure = BookingClosure(client_id=client_id, day=day, note=" ".join((note or "").split())[:120])
    db.add(closure)
    db.commit()
    db.refresh(closure)
    return closure


def delete_closure(db: Session, client_id: uuid.UUID, closure_id: uuid.UUID) -> None:
    closure = db.scalar(select(BookingClosure).where(BookingClosure.id == closure_id, BookingClosure.client_id == client_id))
    if not closure:
        raise BookingError(404, "Closed day not found")
    db.delete(closure)
    db.commit()


# --- Availability -----------------------------------------------------------------


def _overlapping(db: Session, client_id: uuid.UUID, start: datetime, end: datetime, *, ignore: uuid.UUID | None = None) -> int:
    query = select(func.count()).select_from(Appointment).where(
        Appointment.client_id == client_id, Appointment.status == "confirmed",
        Appointment.start_at < end, Appointment.end_at > start,
    )
    if ignore:
        query = query.where(Appointment.id != ignore)
    return db.scalar(query) or 0


def available_starts(
    db: Session, client_id: uuid.UUID, service: BookingService, day: date, *, now: datetime | None = None,
    ignore: uuid.UUID | None = None,
) -> list[datetime]:
    """Start times (aware, in the business's zone) at which ``service`` can be
    booked on ``day``, a date in the business's clock."""
    zone = client_zone(db, client_id)
    settings = get_settings(db, client_id)
    now = now or now_utc()
    earliest = now + timedelta(minutes=settings["min_notice_minutes"])
    latest_day = now.astimezone(zone).date() + timedelta(days=settings["max_days_ahead"])
    if day > latest_day or day < now.astimezone(zone).date():
        return []
    if db.scalar(select(BookingClosure.id).where(BookingClosure.client_id == client_id, BookingClosure.day == day)):
        return []
    duration = timedelta(minutes=service.duration_minutes)
    step = timedelta(minutes=settings["slot_step_minutes"])
    ranges = [r for r in get_hours(db, client_id) if r.weekday == day.weekday()]
    if not ranges:
        return []
    day_start = datetime.combine(day, time.min, tzinfo=zone)
    taken = db.execute(
        select(Appointment.start_at, Appointment.end_at).where(
            Appointment.client_id == client_id, Appointment.status == "confirmed",
            Appointment.start_at < day_start + timedelta(days=2), Appointment.end_at > day_start - timedelta(days=1),
            *([Appointment.id != ignore] if ignore else []),
        )
    ).all()
    starts: list[datetime] = []
    for open_range in ranges:
        cursor = datetime.combine(day, open_range.start_time, tzinfo=zone)
        close = datetime.combine(day, open_range.end_time, tzinfo=zone)
        while cursor + duration <= close:
            end = cursor + duration
            busy = sum(1 for s, e in taken if s < end and e > cursor)
            if cursor >= earliest and busy < settings["capacity"]:
                starts.append(cursor)
            cursor += step
    return starts


def next_open_days(db: Session, client_id: uuid.UUID, service: BookingService, from_day: date, *, days: int = 3,
                   look_ahead: int = 21, now: datetime | None = None) -> list[tuple[date, list[datetime]]]:
    found: list[tuple[date, list[datetime]]] = []
    for offset in range(look_ahead):
        day = from_day + timedelta(days=offset)
        starts = available_starts(db, client_id, service, day, now=now)
        if starts:
            found.append((day, starts))
            if len(found) >= days:
                break
    return found


# --- Appointments ----------------------------------------------------------------------


def _reference(db: Session, client_id: uuid.UUID) -> str:
    for _ in range(20):
        code = "".join(secrets.choice(_REFERENCE_ALPHABET) for _ in range(6))
        if not db.scalar(select(Appointment.id).where(Appointment.client_id == client_id, Appointment.reference == code)):
            return code
    raise BookingError(500, "Could not generate a booking reference")


def _lock_calendar(db: Session, client_id: uuid.UUID) -> None:
    """Serialize bookings of one client: the check and the insert happen while
    holding its settings row, so two customers cannot both take the last seat."""
    if db.get(BookingSettings, client_id) is None:
        db.add(BookingSettings(client_id=client_id, **DEFAULTS))
        db.flush()
    db.execute(select(BookingSettings).where(BookingSettings.client_id == client_id).with_for_update())


def phones_match(a: str | None, b: str | None) -> bool:
    """The same number written two ways ("809-555-1234", "18095551234")."""
    da, db_ = normalize_phone(a), normalize_phone(b)
    if not da or not db_:
        return False
    n = 10 if min(len(da), len(db_)) >= 10 else 7
    return da[-n:] == db_[-n:]


def _contact_for(db: Session, client_id: uuid.UUID, phone: str | None) -> uuid.UUID | None:
    digits = normalize_phone(phone)
    if not digits:
        return None
    exact = db.scalar(select(Contact.id).where(Contact.client_id == client_id, Contact.phone == digits))
    if exact:
        return exact
    suffix = digits[-10:] if len(digits) >= 10 else digits
    return db.scalar(select(Contact.id).where(Contact.client_id == client_id, Contact.phone.like(f"%{suffix}")).limit(1))


def book(
    db: Session, client_id: uuid.UUID, service: BookingService, start: datetime, *, customer_name: str,
    customer_phone: str = "", notes: str = "", source: str = "agent", agent_id: uuid.UUID | None = None,
    enforce_rules: bool = True, now: datetime | None = None, customer: "Customer | None" = None,
) -> Appointment:
    """Take an appointment. ``enforce_rules`` (the agent) only accepts a start
    that ``available_starts`` offers; staff may book outside the hours, but
    never over a full slot."""
    name = " ".join((customer_name or "").split())[:MAX_CUSTOMER_NAME_CHARS]
    if not name:
        raise BookingError(422, "The appointment needs the customer's name")
    if start.tzinfo is None:
        raise BookingError(422, "The start time needs a timezone")
    if not service.active and enforce_rules:
        raise BookingError(409, f"'{service.name}' is not being booked right now")
    phone = " ".join((customer_phone or "").split())[:40]
    end = start + timedelta(minutes=service.duration_minutes)
    _lock_calendar(db, client_id)
    zone = client_zone(db, client_id)
    if enforce_rules:
        allowed = available_starts(db, client_id, service, start.astimezone(zone).date(), now=now)
        if start not in allowed:
            db.rollback()
            raise BookingError(409, "That time is not available")
    elif _overlapping(db, client_id, start, end) >= get_settings(db, client_id)["capacity"]:
        db.rollback()
        raise BookingError(409, "That time is already full")
    appointment = Appointment(
        client_id=client_id, service_id=service.id, service_name=service.name, start_at=start, end_at=end,
        customer_name=name, customer_phone=phone,
        # From a chat, the appointment belongs to whoever is writing, whatever
        # number they typed; staff bookings are matched to a contact by phone.
        contact_id=(customer.contact_id if customer and customer.contact_id else _contact_for(db, client_id, phone)),
        conversation_id=customer.conversation_id if customer else None,
        notes=(notes or "").strip()[:MAX_NOTES_CHARS], status="confirmed", source=source, agent_id=agent_id,
        reference=_reference(db, client_id),
    )
    db.add(appointment)
    db.commit()
    db.refresh(appointment)
    return appointment


def list_appointments(db: Session, client_id: uuid.UUID, start: datetime, end: datetime, *, include_cancelled: bool = False) -> list[Appointment]:
    query = select(Appointment).where(Appointment.client_id == client_id, Appointment.start_at < end, Appointment.end_at > start)
    if not include_cancelled:
        query = query.where(Appointment.status == "confirmed")
    return list(db.scalars(query.order_by(Appointment.start_at)).all())


def get_appointment(db: Session, client_id: uuid.UUID, appointment_id: uuid.UUID) -> Appointment:
    appointment = db.scalar(select(Appointment).where(Appointment.id == appointment_id, Appointment.client_id == client_id))
    if not appointment:
        raise BookingError(404, "Appointment not found")
    return appointment


def cancel(db: Session, appointment: Appointment) -> Appointment:
    if appointment.status != "cancelled":
        appointment.status = "cancelled"
        appointment.cancelled_at = now_utc()
        appointment.updated_at = now_utc()
        db.commit()
        db.refresh(appointment)
    return appointment


def update_appointment(db: Session, client_id: uuid.UUID, appointment_id: uuid.UUID, fields: dict) -> Appointment:
    """Staff edits: notes, name, phone, a new start (checked against capacity),
    or ``status: cancelled``."""
    appointment = get_appointment(db, client_id, appointment_id)
    if fields.get("status") == "cancelled":
        return cancel(db, appointment)
    if appointment.status == "cancelled":
        raise BookingError(409, "A cancelled appointment cannot be changed")
    if "start_at" in fields and fields["start_at"] is not None:
        start = fields["start_at"]
        if start.tzinfo is None:
            raise BookingError(422, "The start time needs a timezone")
        end = start + (appointment.end_at - appointment.start_at)
        _lock_calendar(db, client_id)
        if _overlapping(db, client_id, start, end, ignore=appointment.id) >= get_settings(db, client_id)["capacity"]:
            db.rollback()
            raise BookingError(409, "That time is already full")
        appointment.start_at, appointment.end_at = start, end
    if "customer_name" in fields and fields["customer_name"] is not None:
        name = " ".join(fields["customer_name"].split())[:MAX_CUSTOMER_NAME_CHARS]
        if not name:
            raise BookingError(422, "The appointment needs the customer's name")
        appointment.customer_name = name
    if "customer_phone" in fields and fields["customer_phone"] is not None:
        appointment.customer_phone = " ".join(fields["customer_phone"].split())[:40]
        appointment.contact_id = _contact_for(db, client_id, appointment.customer_phone)
    if "notes" in fields and fields["notes"] is not None:
        appointment.notes = fields["notes"].strip()[:MAX_NOTES_CHARS]
    appointment.updated_at = now_utc()
    db.commit()
    db.refresh(appointment)
    return appointment




@dataclass(frozen=True)
class Customer:
    """Who is writing, as the conversation proves it, never as the model says.

    ``verified_phone`` is set only where the channel itself carries the number
    (WhatsApp, a phone call). ``rehearsal`` is the playground, where staff test
    as anyone and the phone the model passes is taken at its word."""

    conversation_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    verified_phone: str | None = None
    rehearsal: bool = False

    @property
    def known(self) -> bool:
        return self.rehearsal or bool(self.conversation_id or self.contact_id or self.verified_phone)


def owns(appointment: Appointment, customer: Customer, claimed_phone: str | None = None) -> bool:
    """Whether ``customer`` may see and cancel ``appointment`` from a chat."""
    if customer.rehearsal:
        return phones_match(appointment.customer_phone, claimed_phone)
    if customer.contact_id and appointment.contact_id == customer.contact_id:
        return True
    if customer.conversation_id and appointment.conversation_id == customer.conversation_id:
        return True
    return bool(customer.verified_phone) and phones_match(appointment.customer_phone, customer.verified_phone)


def upcoming_for_customer(db: Session, client_id: uuid.UUID, customer: Customer, claimed_phone: str | None = None,
                          *, now: datetime | None = None) -> list[Appointment]:
    if not customer.known:
        return []
    now = now or now_utc()
    rows = db.scalars(
        select(Appointment).where(
            Appointment.client_id == client_id, Appointment.status == "confirmed", Appointment.end_at > now,
        ).order_by(Appointment.start_at)
    ).all()
    return [row for row in rows if owns(row, customer, claimed_phone)]


def find_by_reference(db: Session, client_id: uuid.UUID, reference: str) -> Appointment | None:
    code = (reference or "").strip().upper().replace(" ", "")
    if not code:
        return None
    return db.scalar(select(Appointment).where(Appointment.client_id == client_id, Appointment.reference == code))


def has_active_services(db: Session, client_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(BookingService.id).where(BookingService.client_id == client_id, BookingService.active.is_(True)).limit(1)))


def utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc)
