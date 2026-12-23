"""Per-sub-broker Config: owner_admin_id on charge, spread and swap configs.

NULL = a platform row (every existing row). A sub-broker manages only their
own rows. For their clients, instrument → segment → default rows resolve in
the sub-broker's own rows first, then the platform's (instrument_pricing).
The broadcast price stream keeps using the platform's spread only; a
sub-broker's own spread is applied to their clients' quotes everywhere they
see or trade a price (tenant_quotes).

config.view / config.update were granted to sub-brokers in 0076.

Revision ID: 0074
Revises: 0073
"""
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None

TABLES = ("charge_configs", "spread_configs", "swap_configs")


def upgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS owner_admin_id UUID REFERENCES users(id);")
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_{t}_owner ON {t}(owner_admin_id, scope);")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP INDEX IF EXISTS ix_{t}_owner;")
        op.execute(f"ALTER TABLE {t} DROP COLUMN IF EXISTS owner_admin_id;")
