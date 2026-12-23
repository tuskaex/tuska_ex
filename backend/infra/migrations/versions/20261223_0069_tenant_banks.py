"""Per-sub-broker deposit banks: bank_accounts.owner_admin_id.

NULL = the platform's bank (every existing row). A sub-broker manages only
their own banks; their clients are shown their sub-broker's active banks, and
the platform's while the sub-broker has none.

Also grants the Banks section (banks.view/create/update) to every existing
sub-broker, as part of their standard section set.

Revision ID: 0069
Revises: 0068
"""
from alembic import op

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE bank_accounts ADD COLUMN IF NOT EXISTS owner_admin_id UUID REFERENCES users(id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_bank_accounts_owner_active ON bank_accounts(owner_admin_id, is_active);")
    grant_to_sub_admins(["banks.view", "banks.create", "banks.update"])


def grant_to_sub_admins(perms: list[str]) -> None:
    """Add perms to every sub-broker's extra_permissions (idempotent)."""
    arr = ", ".join(f"'{p}'" for p in perms)
    op.execute(
        f"""
        UPDATE employees e
           SET extra_permissions = (
                 SELECT jsonb_agg(DISTINCT x ORDER BY x)
                   FROM jsonb_array_elements_text(
                          COALESCE(e.extra_permissions, '[]'::jsonb) || to_jsonb(ARRAY[{arr}])
                        ) AS x
               )
          FROM users u
         WHERE u.id = e.user_id AND u.role = 'sub_admin' AND e.role = 'sub_admin';
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_bank_accounts_owner_active;")
    op.execute("ALTER TABLE bank_accounts DROP COLUMN IF EXISTS owner_admin_id;")
