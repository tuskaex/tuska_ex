"""Per-sub-broker Settings: tenant_settings.

A sub-broker's own values for the settings they may set for their clients
(settings_store.TENANT_OVERRIDABLE: registrations, email verification,
deposits/withdrawals on-off, trade limits, margin-call / stop-out levels).
The effective value is merged with the platform's and can only be stricter.
Maintenance mode, LP keys and everything else stay platform-only.

Also grants settings.view / settings.edit to every existing sub-broker (the
deposit-wallets page that shares these strings stays platform-only).

Revision ID: 0075
Revises: 0074
"""
from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_settings (
            owner_admin_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            key VARCHAR(100) NOT NULL,
            value JSONB NOT NULL,
            updated_by UUID REFERENCES users(id),
            updated_at TIMESTAMPTZ DEFAULT now(),
            PRIMARY KEY (owner_admin_id, key)
        );
        """
    )
    op.execute(
        """
        UPDATE employees e
           SET extra_permissions = (
                 SELECT jsonb_agg(DISTINCT x ORDER BY x)
                   FROM jsonb_array_elements_text(
                          COALESCE(e.extra_permissions, '[]'::jsonb) || '["settings.view", "settings.edit"]'::jsonb
                        ) AS x
               )
          FROM users u
         WHERE u.id = e.user_id AND u.role = 'sub_admin' AND e.role = 'sub_admin';
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tenant_settings;")
