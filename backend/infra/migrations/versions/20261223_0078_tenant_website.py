"""Sub-brokers' own public website.

users.website_enabled: when on, a sub-broker's domain serves their own
website — a separate site, nothing from the platform's — instead of going
straight to the login screen. website_headline / website_subheadline /
website_about are its copy; company_legal_name and company_address are what
its footer, contact and legal pages name as the operating company
(support_email / support_whatsapp already exist).

Revision ID: 0078
Revises: 0077
"""
from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS website_enabled BOOLEAN NOT NULL DEFAULT FALSE;")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS company_legal_name VARCHAR(200);")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS company_address TEXT;")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS website_headline VARCHAR(120);")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS website_subheadline VARCHAR(300);")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS website_about TEXT;")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS website_about;")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS website_subheadline;")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS website_headline;")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS company_address;")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS company_legal_name;")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS website_enabled;")
