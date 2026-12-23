"""Per-sub-broker account types: account_groups.owner_admin_id.

NULL = a platform account type (every existing row). A sub-broker manages
only their own types. Once a sub-broker has any active type of a kind (live
or demo), their clients are offered only those; until then the platform's,
as before. Existing accounts keep the type they were opened with.

Also grants config.view / config.update (Account types and Config share
them) to every existing sub-broker.

Revision ID: 0073
Revises: 0072
"""
from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE account_groups ADD COLUMN IF NOT EXISTS owner_admin_id UUID REFERENCES users(id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_account_groups_owner ON account_groups(owner_admin_id, is_demo, is_active);")
    op.execute(
        """
        UPDATE employees e
           SET extra_permissions = (
                 SELECT jsonb_agg(DISTINCT x ORDER BY x)
                   FROM jsonb_array_elements_text(
                          COALESCE(e.extra_permissions, '[]'::jsonb) || '["config.view", "config.update"]'::jsonb
                        ) AS x
               )
          FROM users u
         WHERE u.id = e.user_id AND u.role = 'sub_admin' AND e.role = 'sub_admin';
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_account_groups_owner;")
    op.execute("ALTER TABLE account_groups DROP COLUMN IF EXISTS owner_admin_id;")
