"""Fork: appointments tables.

Revision ID: p0002_booking
Revises: p0001_product_catalog
"""

import sqlalchemy as sa
from alembic import op

revision = "p0002_booking"
down_revision = "p0001_product_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "booking_settings",
        sa.Column("client_id", sa.Uuid(), sa.ForeignKey("clients.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("slot_step_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("min_notice_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("max_days_ahead", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("capacity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "booking_services",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("client_id", sa.Uuid(), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("price", sa.Numeric(12, 2), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_booking_services_client_id", "booking_services", ["client_id"])
    op.create_table(
        "booking_hours",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("client_id", sa.Uuid(), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
    )
    op.create_index("ix_booking_hours_client_id", "booking_hours", ["client_id"])
    op.create_table(
        "booking_closures",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("client_id", sa.Uuid(), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("note", sa.String(120), nullable=False, server_default=""),
        sa.UniqueConstraint("client_id", "day", name="uq_booking_closures_client_day"),
    )
    op.create_index("ix_booking_closures_client_id", "booking_closures", ["client_id"])
    op.create_table(
        "appointments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("client_id", sa.Uuid(), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service_id", sa.Uuid(), sa.ForeignKey("booking_services.id", ondelete="SET NULL"), nullable=True),
        sa.Column("service_name", sa.String(120), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("customer_name", sa.String(180), nullable=False),
        sa.Column("customer_phone", sa.String(40), nullable=False, server_default=""),
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="confirmed"),
        sa.Column("source", sa.String(20), nullable=False, server_default="agent"),
        sa.Column("agent_id", sa.Uuid(), sa.ForeignKey("agents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reference", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("client_id", "reference", name="uq_appointments_client_reference"),
    )
    op.create_index("ix_appointments_client_start", "appointments", ["client_id", "start_at"])
    op.create_table(
        "agent_booking_settings",
        sa.Column("agent_id", sa.Uuid(), sa.ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("booking_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("agent_booking_settings")
    op.drop_index("ix_appointments_client_start", table_name="appointments")
    op.drop_table("appointments")
    op.drop_index("ix_booking_closures_client_id", table_name="booking_closures")
    op.drop_table("booking_closures")
    op.drop_index("ix_booking_hours_client_id", table_name="booking_hours")
    op.drop_table("booking_hours")
    op.drop_index("ix_booking_services_client_id", table_name="booking_services")
    op.drop_table("booking_services")
    op.drop_table("booking_settings")
