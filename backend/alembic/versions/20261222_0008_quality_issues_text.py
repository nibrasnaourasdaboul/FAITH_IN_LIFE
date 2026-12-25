"""Store imaging quality metadata as text so preview details are not truncated.

Revision ID: 20261222_0008
Revises: 20261222_0007
Create Date: 2026-12-22
"""

from alembic import op

revision = "20261222_0008"
down_revision = "20261222_0007"
branch_labels = None
depends_on = None


# يوسّع حقل ملاحظات الجودة حتى يحفظ مسار المعاينة كاملاً.
def upgrade() -> None:
    op.execute("ALTER TABLE imaging_quality_checks ALTER COLUMN issues TYPE TEXT")


# يعيد الحقل إلى الطول السابق إن لزم التراجع.
def downgrade() -> None:
    op.execute("ALTER TABLE imaging_quality_checks ALTER COLUMN issues TYPE VARCHAR(255)")
