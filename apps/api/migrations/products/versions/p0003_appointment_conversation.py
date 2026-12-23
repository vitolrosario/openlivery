"""Fork: link appointments to the conversation they were booked in.

Revision ID: p0003_appointment_conversation
Revises: p0002_booking
"""

import sqlalchemy as sa
from alembic import op

revision = "p0003_appointment_conversation"
down_revision = "p0002_booking"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("appointments", sa.Column("conversation_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_appointments_conversation_id", "appointments", "conversations", ["conversation_id"], ["id"], ondelete="SET NULL"
    )


def downgrade() -> None:
    op.drop_constraint("fk_appointments_conversation_id", "appointments", type_="foreignkey")
    op.drop_column("appointments", "conversation_id")
