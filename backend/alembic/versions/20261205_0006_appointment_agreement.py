"""Store a proposed appointment time and whether the reminder was sent.

Revision ID: 20261205_0006
Revises: 20261205_0005
Create Date: 2026-12-05
"""

from alembic import op

revision = "20261205_0006"
down_revision = "20261205_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS proposed_start TIMESTAMPTZ")
    op.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS proposed_end TIMESTAMPTZ")
    op.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS change_reason TEXT")
    op.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS patient_accepted BOOLEAN NOT NULL DEFAULT FALSE")
    op.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS guardian_accepted BOOLEAN NOT NULL DEFAULT FALSE")
    op.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS reminder_sent BOOLEAN NOT NULL DEFAULT FALSE")


def downgrade() -> None:
    op.execute("ALTER TABLE appointments DROP COLUMN IF EXISTS reminder_sent")
    op.execute("ALTER TABLE appointments DROP COLUMN IF EXISTS guardian_accepted")
    op.execute("ALTER TABLE appointments DROP COLUMN IF EXISTS patient_accepted")
    op.execute("ALTER TABLE appointments DROP COLUMN IF EXISTS change_reason")
    op.execute("ALTER TABLE appointments DROP COLUMN IF EXISTS proposed_end")
    op.execute("ALTER TABLE appointments DROP COLUMN IF EXISTS proposed_start")
