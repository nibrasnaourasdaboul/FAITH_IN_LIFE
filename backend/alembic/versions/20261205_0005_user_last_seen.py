"""Store the last time a user was active in the app.

Revision ID: 20261205_0005
Revises: 20261124_0004
Create Date: 2026-12-05
"""

from alembic import op

revision = "20261205_0005"
down_revision = "20261124_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS last_seen_at")
