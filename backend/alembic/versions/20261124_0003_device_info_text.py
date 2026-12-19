"""Widen login session device info so the refresh hash survives a long user agent.

Revision ID: 20261124_0003
Revises: 20261115_0002
Create Date: 2026-11-24
"""

from alembic import op

revision = "20261124_0003"
down_revision = "20261115_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE login_sessions ALTER COLUMN device_info TYPE TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE login_sessions ALTER COLUMN device_info TYPE VARCHAR(255)")
