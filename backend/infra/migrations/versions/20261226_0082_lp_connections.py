"""Add lp_connections: the liquidity providers an admin can connect.

One row per LP connection (pricing + trading FIX sessions). At most one row
is active (partial unique index); the PrimeXM hub polls the active one and
switches its sessions when it changes. Passwords are stored encrypted
(Fernet, key LP_SECRETS_KEY), never in clear.

Revision ID: 0082
Revises: 0081
"""
from alembic import op


revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS lp_connections (
            id UUID PRIMARY KEY,
            name VARCHAR(100) NOT NULL UNIQUE,
            provider VARCHAR(40) NOT NULL DEFAULT 'primexm_fix44',
            notes TEXT,
            pricing_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            pricing_host VARCHAR(255) NOT NULL DEFAULT '',
            pricing_port INTEGER NOT NULL DEFAULT 0,
            pricing_sender_comp_id VARCHAR(64) NOT NULL DEFAULT '',
            pricing_target_comp_id VARCHAR(64) NOT NULL DEFAULT '',
            pricing_username VARCHAR(128) NOT NULL DEFAULT '',
            pricing_password_enc TEXT NOT NULL DEFAULT '',
            pricing_ssl BOOLEAN NOT NULL DEFAULT FALSE,
            trading_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            trading_host VARCHAR(255) NOT NULL DEFAULT '',
            trading_port INTEGER NOT NULL DEFAULT 0,
            trading_sender_comp_id VARCHAR(64) NOT NULL DEFAULT '',
            trading_target_comp_id VARCHAR(64) NOT NULL DEFAULT '',
            trading_username VARCHAR(128) NOT NULL DEFAULT '',
            trading_password_enc TEXT NOT NULL DEFAULT '',
            trading_ssl BOOLEAN NOT NULL DEFAULT TRUE,
            trading_account VARCHAR(128) NOT NULL DEFAULT '',
            is_active BOOLEAN NOT NULL DEFAULT FALSE,
            activated_at TIMESTAMPTZ,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    """)
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_lp_connections_one_active "
        "ON lp_connections (is_active) WHERE is_active;"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS lp_connections;")
