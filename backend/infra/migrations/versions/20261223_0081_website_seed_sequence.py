"""Website variant numbers are never reused.

They were handed out as max(website_seed) + 1, so when the broker holding
the top number was deleted the next new broker got the same number, and
with it the deleted broker's site word for word (HighTrade's site came back
as tradersx.us). They now come from this sequence, which only moves forward
(branding_service.next_website_seed).

Revision ID: 0081
Revises: 0080
"""
from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SEQUENCE IF NOT EXISTS users_website_seed_seq;")
    op.execute("SELECT setval('users_website_seed_seq', GREATEST((SELECT COALESCE(MAX(website_seed), 0) FROM users), 1));")


def downgrade() -> None:
    op.execute("DROP SEQUENCE IF EXISTS users_website_seed_seq;")
