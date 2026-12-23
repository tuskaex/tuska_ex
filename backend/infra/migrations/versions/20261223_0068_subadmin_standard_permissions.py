"""Give every sub-broker exactly the standard section set, nothing more.

The platform owner asked that every sub-broker have the same sections:
Dashboard, Users, Identity verification, Trades, Book Management, Deposits
(with Withdrawals), Transactions, Analytics, Audit logs and Support, with the
actions those pages need to run a book (adjust balances, risk controls). Every
one of these routes is confined to the tenant's own pool.

Unlike 0060 this REPLACES each sub-broker's extra_permissions instead of adding
to it, because "nothing more" means removing grants outside the set (e.g.
dealing-desk actions, delete clients, log in as a client, or stale platform
permissions that the API refuses anyway). Individual grants can still be
changed afterwards from Sub-brokers > Edit > Permissions.

Revision ID: 0068
Revises: 0067
"""
import json

from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None

STANDARD = sorted({
    "analytics.view",                                        # Dashboard
    "users.view",                                            # Users
    "kyc.view", "kyc.manage",                                # Identity verification
    "trades.view", "positions.view", "orders.view",          # Trades
    "trades.manage",                                         # Book Management
    "deposits.view", "deposits.approve", "deposits.reject",  # Deposits + Transactions
    "withdrawals.view", "withdrawals.approve", "withdrawals.reject",
    "exposure.view",                                         # Analytics
    "audit_logs.view",                                       # Audit logs
    "tickets.view", "tickets.reply", "tickets.assign",       # Support
    "users.add_fund", "users.deduct_fund",                   # Adjust balances
    "users.ban", "users.block_trading", "users.kill_switch", # Risk controls
})


def upgrade() -> None:
    perms = json.dumps(STANDARD).replace("'", "''")
    op.execute(
        f"""
        UPDATE employees e
           SET extra_permissions = '{perms}'::jsonb
          FROM users u
         WHERE u.id = e.user_id
           AND u.role = 'sub_admin'
           AND e.role = 'sub_admin';
        """
    )


def downgrade() -> None:
    # The previous per-tenant sets aren't recoverable; leave grants as they are.
    pass
