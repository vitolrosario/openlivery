"""Fork: appointments. A client's bookable services, opening hours, closed days
and the appointments taken against them.

Kept out of ``models.py`` like the product catalog, so the fork merges upstream
without touching it. Every table hangs off ``clients`` (or ``agents``) through a
foreign key with ``ON DELETE CASCADE``; nothing is declared on upstream models.

Times are stored in UTC. The business's own clock is ``Client.timezone``: hours
and closed days are read in it, and the agent offers times in it.
"""

import uuid
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .models import new_uuid, now_utc


class BookingSettings(Base):
    """How a client's calendar slices time. A client with no row uses the
    defaults. The row is also what a booking locks, so two bookings for the
    same client never pass the availability check at the same time."""

    __tablename__ = "booking_settings"

    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), primary_key=True)
    # Offered start times are this many minutes apart.
    slot_step_minutes: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    # How long before a start time it can still be booked.
    min_notice_minutes: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    # How far ahead the calendar opens.
    max_days_ahead: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    # Appointments that may overlap: chairs, rooms or people working at once.
    capacity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class BookingService(Base):
    __tablename__ = "booking_services"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    duration_minutes: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class BookingHours(Base):
    """One open range on a weekday, in the business's clock. A day can have
    several (a lunch break is two ranges); a day with none is closed."""

    __tablename__ = "booking_hours"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    weekday: Mapped[int] = mapped_column(Integer)  # 0 = Monday ... 6 = Sunday
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)


class BookingClosure(Base):
    """A whole day the business does not take appointments: a holiday, a day off."""

    __tablename__ = "booking_closures"
    __table_args__ = (UniqueConstraint("client_id", "day", name="uq_booking_closures_client_day"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)  # in the business's clock
    note: Mapped[str] = mapped_column(String(120), default="", server_default="")


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (
        UniqueConstraint("client_id", "reference", name="uq_appointments_client_reference"),
        Index("ix_appointments_client_start", "client_id", "start_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"))
    service_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("booking_services.id", ondelete="SET NULL"), nullable=True)
    # Kept as booked, so renaming or deleting the service leaves the history readable.
    service_name: Mapped[str] = mapped_column(String(120))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    customer_name: Mapped[str] = mapped_column(String(180))
    customer_phone: Mapped[str] = mapped_column(String(40), default="", server_default="")
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(String(20), default="confirmed", server_default="confirmed")  # confirmed | cancelled
    # Who booked it: the agent, the agency or the client's portal.
    source: Mapped[str] = mapped_column(String(20), default="agent", server_default="agent")
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    # The chat it was booked in. With ``contact_id``, it is what lets a
    # customer manage the appointment from a chat: never a phone they type.
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)
    # Short code the customer quotes to cancel or change it.
    reference: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentBookingSettings(Base):
    """Whether an agent books appointments. An agent with no row books them
    whenever its client has an active service."""

    __tablename__ = "agent_booking_settings"

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    booking_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
