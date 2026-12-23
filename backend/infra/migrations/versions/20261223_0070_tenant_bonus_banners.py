"""Per-sub-broker bonus offers and banners.

Adds owner_admin_id (NULL = platform, every existing row) to bonus_offers and
banners. A sub-broker manages only their own; clients get only their own
owner's: a sub-broker's clients no longer receive platform bonus offers or
see the platform's (TuskaEx-branded) banners.

Ported from TradesX 0073, which also scoped contests; TuskaEx has no
contests table, so that part is left out.

Also grants the Bonus and Banners sections to every existing
sub-broker, as part of their standard section set.

Revision ID: 0070
Revises: 0069
"""
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None

TABLES = ("bonus_offers", "banners")
PERMS = [
    "bonus.view", "bonus.create", "bonus.update",
    "banners.view", "banners.create", "banners.update", "banners.delete",
]


def upgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS owner_admin_id UUID REFERENCES users(id);")
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_{t}_owner ON {t}(owner_admin_id);")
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
    for t in TABLES:
        op.execute(f"DROP INDEX IF EXISTS ix_{t}_owner;")
        op.execute(f"ALTER TABLE {t} DROP COLUMN IF EXISTS owner_admin_id;")
