"""Add encrypted imaging API credentials for the multi-model agent.

Revision ID: 20261222_0007
Revises: 20261221_0007
Create Date: 2026-12-22
"""

from alembic import op

revision = "20261222_0007"
down_revision = "20261221_0007"
branch_labels = None
depends_on = None


# ينشئ جدول مفاتيح تحليل الصور إن لم يكن موجوداً.
def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS imaging_api_credentials (
            credential_id UUID PRIMARY KEY,
            admin_id UUID REFERENCES admin_profiles(admin_id) ON DELETE SET NULL,
            provider VARCHAR(40) NOT NULL,
            display_name VARCHAR(160) NOT NULL,
            model_name VARCHAR(160) NOT NULL,
            base_url TEXT,
            api_key_encrypted TEXT NOT NULL,
            api_key_mask VARCHAR(80) NOT NULL,
            is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            verification_status VARCHAR(40) NOT NULL DEFAULT 'pending',
            last_verified_at TIMESTAMPTZ,
            last_error TEXT,
            created_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_imaging_api_credentials_credential_id ON imaging_api_credentials (credential_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_imaging_api_credentials_admin_id ON imaging_api_credentials (admin_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_imaging_api_credentials_provider ON imaging_api_credentials (provider)")


# يحذف جدول مفاتيح تحليل الصور عند التراجع.
def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS imaging_api_credentials")
