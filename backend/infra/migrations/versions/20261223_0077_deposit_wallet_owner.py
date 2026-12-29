"""Sub-brokers' own on-chain deposit wallets.

admin_deposit_wallets gains owner_admin_id (NULL = the platform's wallet,
otherwise the sub-broker whose clients deposit to it). The one-active-row rule
becomes per owner: one active address per (owner, network, asset, is_testnet).
The older (network, asset) index from 0039 is folded into it.

Also lets deposits carry the on-chain flow's own statuses: 'submitted' (tx
hash received, awaiting confirmations) and 'manual_review' (verifier gave
up). The original CHECK never allowed them, so recording a tx hash failed.

Revision ID: 0077
Revises: 0076
"""
from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None

_PLATFORM = "'00000000-0000-0000-0000-000000000000'::uuid"
_DEPOSIT_STATUSES = ("pending", "approved", "rejected", "auto_approved", "initiated",
                     "submitted", "manual_review")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE admin_deposit_wallets "
        "ADD COLUMN IF NOT EXISTS owner_admin_id UUID NULL REFERENCES users(id) ON DELETE CASCADE;"
    )
    op.execute("DROP INDEX IF EXISTS ix_admin_deposit_wallets_active;")
    op.execute("DROP INDEX IF EXISTS ux_admin_deposit_wallets_active_per_chain;")
    op.execute(f"""
        CREATE UNIQUE INDEX ux_admin_deposit_wallets_active_per_chain
            ON admin_deposit_wallets (COALESCE(owner_admin_id, {_PLATFORM}), network, asset, is_testnet)
         WHERE is_active = TRUE;
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_admin_deposit_wallets_owner "
        "ON admin_deposit_wallets (owner_admin_id);"
    )
    vals = ", ".join(f"'{v}'" for v in _DEPOSIT_STATUSES)
    op.execute("ALTER TABLE deposits DROP CONSTRAINT IF EXISTS deposits_status_check;")
    op.execute(f"ALTER TABLE deposits ADD CONSTRAINT deposits_status_check CHECK (status IN ({vals}));")


def downgrade() -> None:
    # deposits_status_check stays widened: narrowing it could reject live rows.
    op.execute("DELETE FROM admin_deposit_wallets WHERE owner_admin_id IS NOT NULL;")
    op.execute("DROP INDEX IF EXISTS ix_admin_deposit_wallets_owner;")
    op.execute("DROP INDEX IF EXISTS ux_admin_deposit_wallets_active_per_chain;")
    op.execute("ALTER TABLE admin_deposit_wallets DROP COLUMN IF EXISTS owner_admin_id;")
    op.execute("""
        CREATE UNIQUE INDEX ux_admin_deposit_wallets_active_per_chain
            ON admin_deposit_wallets (network, asset, is_testnet)
         WHERE is_active = TRUE;
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ix_admin_deposit_wallets_active
            ON admin_deposit_wallets (network, asset)
         WHERE is_active = TRUE;
    """)
