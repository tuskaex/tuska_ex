"""Per-sub-broker Social and Business (IB) admin.

Social and Business data is already tied to users, so a sub-broker's view is
derived from their clients' pool. What was global and becomes per owner:

  * ib_commission_plans.owner_admin_id (NULL = platform). A sub-broker's IBs
    use the sub-broker's default plan, else the platform's.
  * MLM split: a sub-broker's values live in system_settings under
    "mlm_levels:<id>" / "mlm_distribution:<id>", falling back to the platform's.

Also grants the Social and Business sections to every existing sub-broker.

Revision ID: 0071
Revises: 0070
"""
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None

PERMS = ["social.view", "social.manage", "ib.view", "ib.manage"]


def upgrade() -> None:
    op.execute("ALTER TABLE ib_commission_plans ADD COLUMN IF NOT EXISTS owner_admin_id UUID REFERENCES users(id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_ib_commission_plans_owner ON ib_commission_plans(owner_admin_id);")
    arr = ", ".join(f"'{p}'" for p in PERMS)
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
    op.execute("DROP INDEX IF EXISTS ix_ib_commission_plans_owner;")
    op.execute("ALTER TABLE ib_commission_plans DROP COLUMN IF EXISTS owner_admin_id;")
