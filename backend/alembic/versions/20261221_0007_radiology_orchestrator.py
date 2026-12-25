"""Bridge a database already stamped at the earlier radiology revision.

Revision ID: 20261221_0007
Revises: 20261205_0006
Create Date: 2026-12-21
"""

from alembic import op

revision = "20261221_0007"
down_revision = "20261205_0006"
branch_labels = None
depends_on = None


# يثبّت أعمدة مسار الأشعة السابق إن كانت القاعدة جديدة، ويتجاهلها إن كانت موجودة.
def upgrade() -> None:
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS scan_id UUID")
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS pipeline_status VARCHAR(255)")
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS detected_modality VARCHAR(255)")
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS anatomical_view VARCHAR(255)")
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS roi_json TEXT")
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS original_uri TEXT")
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS processed_uri TEXT")
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS overlay_uri TEXT")
    op.execute("ALTER TABLE imaging_studies ADD COLUMN IF NOT EXISTS pipeline_error TEXT")


# لا يحذف الأعمدة السابقة حتى لا تُفقد بيانات دراسات قائمة.
def downgrade() -> None:
    return
