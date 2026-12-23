"""Sub-brokers' own staff: grant staff.manage.

Staff are users with role 'tenant_staff' and assigned_admin_id = their
sub-broker, with an employees row (role 'tenant_staff') holding the
permissions the sub-broker gave them, capped at the sub-broker's own on every
request. The users / employees role CHECK constraints gain 'tenant_staff',
and every existing sub-broker is granted the Employees section
(staff.manage) to manage their team.

Revision ID: 0076
Revises: 0075
"""
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


_USER_ROLES = ("user", "admin", "super_admin", "ib", "sub_broker", "master_trader", "sub_admin")
_EMP_ROLES = ("super_admin", "trade_manager", "support", "finance", "risk_manager", "marketing", "sub_admin")


def _roles(table: str, roles: tuple) -> None:
    vals = ", ".join(f"'{r}'" for r in roles)
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {table}_role_check;")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_role_check CHECK (role IN ({vals}));")


def upgrade() -> None:
    _roles("users", _USER_ROLES + ("tenant_staff",))
    _roles("employees", _EMP_ROLES + ("tenant_staff",))
    op.execute(
        """
        UPDATE employees e
           SET extra_permissions = (
                 SELECT jsonb_agg(DISTINCT x ORDER BY x)
                   FROM jsonb_array_elements_text(
                          COALESCE(e.extra_permissions, '[]'::jsonb) || '["staff.manage"]'::jsonb
                        ) AS x
               )
          FROM users u
         WHERE u.id = e.user_id AND u.role = 'sub_admin' AND e.role = 'sub_admin';
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM employees WHERE role = 'tenant_staff';")
    op.execute("UPDATE users SET status = 'suspended', role = 'user' WHERE role = 'tenant_staff';")
    _roles("users", _USER_ROLES)
    _roles("employees", _EMP_ROLES)
