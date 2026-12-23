"""Per-sub-broker Admin audit logs: audit_logs.tenant_id.

tenant_id is the sub-broker whose admin panel an action happened in (NULL =
the platform). write_audit_log stamps it from the acting admin; past actions
taken by a sub-broker are backfilled to that sub-broker. A sub-broker's Admin
audit logs page shows only their own panel's actions, under its own
permission admin_audit_logs.view, which every existing sub-broker is granted.

Revision ID: 0072
Revises: 0071
"""
from alembic import op

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS tenant_id UUID REFERENCES users(id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_audit_logs_tenant_created ON audit_logs(tenant_id, created_at DESC);")
    op.execute(
        """
        UPDATE audit_logs a
           SET tenant_id = a.admin_id
          FROM users u
         WHERE u.id = a.admin_id AND u.role = 'sub_admin' AND a.tenant_id IS NULL;
        """
    )
    op.execute(
        """
        UPDATE employees e
           SET extra_permissions = (
                 SELECT jsonb_agg(DISTINCT x ORDER BY x)
                   FROM jsonb_array_elements_text(
                          COALESCE(e.extra_permissions, '[]'::jsonb) || '["admin_audit_logs.view"]'::jsonb
                        ) AS x
               )
          FROM users u
         WHERE u.id = e.user_id AND u.role = 'sub_admin' AND e.role = 'sub_admin';
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_audit_logs_tenant_created;")
    op.execute("ALTER TABLE audit_logs DROP COLUMN IF EXISTS tenant_id;")
