"""Fork: appointments over HTTP, through the same two doors as the catalog.

* ``/clients/{client_id}/booking`` for the agency;
* ``/portal/{slug}/booking`` for the client's portal. Anyone signed in can see
  the agenda and book or cancel appointments, like answering the inbox;
  services, hours, closed days and settings need ``booking.manage``.

Times in and out of the agenda are the business's local clock
(``Client.timezone``), written ``YYYY-MM-DDTHH:MM``; the API also returns the
UTC instant.
"""

import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import Agent, Client, User
from ..models_booking import Appointment
from ..portal_permissions import BOOKING_MANAGE
from ..services import booking
from .portal import _portal_client, require_permission


# --- Schemas ----------------------------------------------------------------------


class SettingsIn(BaseModel):
    slot_step_minutes: int | None = None
    min_notice_minutes: int | None = None
    max_days_ahead: int | None = None
    capacity: int | None = None


class SettingsOut(BaseModel):
    slot_step_minutes: int
    min_notice_minutes: int
    max_days_ahead: int
    capacity: int
    timezone: str


class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=booking.MAX_NAME_CHARS)
    description: str = Field(default="", max_length=2000)
    duration_minutes: int
    price: Decimal | None = None
    currency: str | None = Field(default=None, max_length=3)
    active: bool = True


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=booking.MAX_NAME_CHARS)
    description: str | None = Field(default=None, max_length=2000)
    duration_minutes: int | None = None
    price: Decimal | None = None
    currency: str | None = Field(default=None, max_length=3)
    active: bool | None = None


class ServiceOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    duration_minutes: int
    price: Decimal | None
    currency: str | None
    active: bool
    position: int


class HoursRange(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")


class HoursIn(BaseModel):
    ranges: list[HoursRange] = Field(max_length=7 * booking.MAX_RANGES_PER_DAY)


class ClosureIn(BaseModel):
    day: date
    note: str = Field(default="", max_length=120)


class ClosureOut(BaseModel):
    id: uuid.UUID
    day: date
    note: str


class AvailabilityOut(BaseModel):
    day: date
    timezone: str
    times: list[str]


class AppointmentIn(BaseModel):
    service_id: uuid.UUID
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
    customer_name: str = Field(min_length=1, max_length=booking.MAX_CUSTOMER_NAME_CHARS)
    customer_phone: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=booking.MAX_NOTES_CHARS)


class AppointmentUpdate(BaseModel):
    start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
    customer_name: str | None = Field(default=None, min_length=1, max_length=booking.MAX_CUSTOMER_NAME_CHARS)
    customer_phone: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=booking.MAX_NOTES_CHARS)
    status: Literal["cancelled"] | None = None


class AppointmentOut(BaseModel):
    id: uuid.UUID
    reference: str
    service_id: uuid.UUID | None
    service_name: str
    start_at: datetime
    end_at: datetime
    start_local: str
    end_local: str
    customer_name: str
    customer_phone: str
    contact_id: uuid.UUID | None
    notes: str
    status: str
    source: str
    created_at: datetime


class AgentBookingSettings(BaseModel):
    booking_enabled: bool


def _raise(exc: booking.BookingError):
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


def _service_out(service) -> ServiceOut:
    return ServiceOut(
        id=service.id, name=service.name, description=service.description, duration_minutes=service.duration_minutes,
        price=service.price, currency=service.currency, active=service.active, position=service.position,
    )


def _appointment_out(appointment: Appointment, zone) -> AppointmentOut:
    return AppointmentOut(
        id=appointment.id, reference=appointment.reference, service_id=appointment.service_id,
        service_name=appointment.service_name, start_at=appointment.start_at, end_at=appointment.end_at,
        start_local=appointment.start_at.astimezone(zone).strftime("%Y-%m-%dT%H:%M"),
        end_local=appointment.end_at.astimezone(zone).strftime("%Y-%m-%dT%H:%M"),
        customer_name=appointment.customer_name, customer_phone=appointment.customer_phone,
        contact_id=appointment.contact_id, notes=appointment.notes, status=appointment.status,
        source=appointment.source, created_at=appointment.created_at,
    )


def _local(value: str, zone) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M").replace(tzinfo=zone)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Write the time as YYYY-MM-DDTHH:MM") from exc


# --- Shared routes --------------------------------------------------------------------


def _booking_routes(router: APIRouter, prefix: str, resolve: Callable, manage: list, source: str) -> None:
    @router.get(f"{prefix}/settings", response_model=SettingsOut)
    def get_settings(client: Client = Depends(resolve), db: Session = Depends(get_db)):
        return booking.get_settings(db, client.id)

    @router.put(f"{prefix}/settings", response_model=SettingsOut, dependencies=manage)
    def put_settings(payload: SettingsIn, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            return booking.set_settings(db, client.id, payload.model_dump(exclude_unset=True))
        except booking.BookingError as exc:
            _raise(exc)

    @router.get(f"{prefix}/services", response_model=list[ServiceOut])
    def list_services(client: Client = Depends(resolve), db: Session = Depends(get_db)):
        return [_service_out(s) for s in booking.list_services(db, client.id)]

    @router.post(f"{prefix}/services", response_model=ServiceOut, status_code=status.HTTP_201_CREATED, dependencies=manage)
    def create_service(payload: ServiceIn, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            return _service_out(booking.create_service(db, client.id, payload.model_dump()))
        except booking.BookingError as exc:
            _raise(exc)

    @router.patch(f"{prefix}/services/{{service_id}}", response_model=ServiceOut, dependencies=manage)
    def update_service(service_id: uuid.UUID, payload: ServiceUpdate, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            return _service_out(booking.update_service(db, client.id, service_id, payload.model_dump(exclude_unset=True)))
        except booking.BookingError as exc:
            _raise(exc)

    @router.delete(f"{prefix}/services/{{service_id}}", status_code=status.HTTP_204_NO_CONTENT, dependencies=manage)
    def delete_service(service_id: uuid.UUID, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            booking.delete_service(db, client.id, service_id)
        except booking.BookingError as exc:
            _raise(exc)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get(f"{prefix}/hours", response_model=HoursIn)
    def get_hours(client: Client = Depends(resolve), db: Session = Depends(get_db)):
        return HoursIn(ranges=[
            HoursRange(weekday=r.weekday, start_time=r.start_time.strftime("%H:%M"), end_time=r.end_time.strftime("%H:%M"))
            for r in booking.get_hours(db, client.id)
        ])

    @router.put(f"{prefix}/hours", response_model=HoursIn, dependencies=manage)
    def put_hours(payload: HoursIn, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            rows = booking.set_hours(db, client.id, [r.model_dump() for r in payload.ranges])
        except booking.BookingError as exc:
            _raise(exc)
        return HoursIn(ranges=[
            HoursRange(weekday=r.weekday, start_time=r.start_time.strftime("%H:%M"), end_time=r.end_time.strftime("%H:%M"))
            for r in rows
        ])

    @router.get(f"{prefix}/closures", response_model=list[ClosureOut])
    def list_closures(client: Client = Depends(resolve), db: Session = Depends(get_db)):
        return [ClosureOut(id=c.id, day=c.day, note=c.note) for c in booking.list_closures(db, client.id)]

    @router.post(f"{prefix}/closures", response_model=ClosureOut, status_code=status.HTTP_201_CREATED, dependencies=manage)
    def add_closure(payload: ClosureIn, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            closure = booking.add_closure(db, client.id, payload.day, payload.note)
        except booking.BookingError as exc:
            _raise(exc)
        return ClosureOut(id=closure.id, day=closure.day, note=closure.note)

    @router.delete(f"{prefix}/closures/{{closure_id}}", status_code=status.HTTP_204_NO_CONTENT, dependencies=manage)
    def delete_closure(closure_id: uuid.UUID, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            booking.delete_closure(db, client.id, closure_id)
        except booking.BookingError as exc:
            _raise(exc)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get(f"{prefix}/availability", response_model=AvailabilityOut)
    def availability(service_id: uuid.UUID, day: date = Query(alias="date"), client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            service = booking.get_service(db, client.id, service_id)
        except booking.BookingError as exc:
            _raise(exc)
        zone = booking.client_zone(db, client.id)
        starts = booking.available_starts(db, client.id, service, day)
        return AvailabilityOut(day=day, timezone=zone.key, times=[s.strftime("%H:%M") for s in starts])

    @router.get(f"{prefix}/appointments", response_model=list[AppointmentOut])
    def list_appointments(
        from_: date = Query(alias="from"), to: date = Query(), include_cancelled: bool = False,
        client: Client = Depends(resolve), db: Session = Depends(get_db),
    ):
        if to < from_ or (to - from_).days > 92:
            raise HTTPException(status_code=422, detail="Pick a range of at most three months, oldest day first")
        zone = booking.client_zone(db, client.id)
        start = datetime.combine(from_, time.min, tzinfo=zone)
        end = datetime.combine(to + timedelta(days=1), time.min, tzinfo=zone)
        rows = booking.list_appointments(db, client.id, start, end, include_cancelled=include_cancelled)
        return [_appointment_out(a, zone) for a in rows]

    @router.post(f"{prefix}/appointments", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
    def create_appointment(payload: AppointmentIn, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        zone = booking.client_zone(db, client.id)
        try:
            service = booking.get_service(db, client.id, payload.service_id)
            appointment = booking.book(
                db, client.id, service, _local(payload.start, zone), customer_name=payload.customer_name,
                customer_phone=payload.customer_phone, notes=payload.notes, source=source, enforce_rules=False,
            )
        except booking.BookingError as exc:
            _raise(exc)
        return _appointment_out(appointment, zone)

    @router.patch(f"{prefix}/appointments/{{appointment_id}}", response_model=AppointmentOut)
    def update_appointment(appointment_id: uuid.UUID, payload: AppointmentUpdate, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        zone = booking.client_zone(db, client.id)
        fields = payload.model_dump(exclude_unset=True)
        if fields.get("start"):
            fields["start_at"] = _local(fields.pop("start"), zone)
        try:
            appointment = booking.update_appointment(db, client.id, appointment_id, fields)
        except booking.BookingError as exc:
            _raise(exc)
        return _appointment_out(appointment, zone)


# --- Agency door ------------------------------------------------------------------------


router = APIRouter(tags=["Booking"])


def _agency_client(client_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Client:
    client = db.scalar(select(Client).where(Client.id == client_id, Client.agency_id == user.agency_id))
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


_booking_routes(router, "/clients/{client_id}/booking", _agency_client, [], "agency")


def _agency_agent(agent_id: uuid.UUID, db: Session, user: User) -> Agent:
    agent = db.scalar(select(Agent).where(Agent.id == agent_id, Agent.agency_id == user.agency_id, Agent.deleted_at.is_(None)))
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@router.get("/agents/{agent_id}/booking/settings", response_model=AgentBookingSettings)
def get_agent_settings(agent_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = _agency_agent(agent_id, db, user)
    return AgentBookingSettings(booking_enabled=booking.agent_booking_enabled(db, agent.id))


@router.put("/agents/{agent_id}/booking/settings", response_model=AgentBookingSettings)
def put_agent_settings(agent_id: uuid.UUID, payload: AgentBookingSettings, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = _agency_agent(agent_id, db, user)
    return AgentBookingSettings(booking_enabled=booking.set_agent_booking_enabled(db, agent.id, payload.booking_enabled))


# --- Portal door ------------------------------------------------------------------------


portal_router = APIRouter(tags=["Booking"])
_booking_routes(portal_router, "/portal/{slug}/booking", _portal_client, [Depends(require_permission(BOOKING_MANAGE))], "portal")
