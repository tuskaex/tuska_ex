"""Sub-broker websites differ from each other.

users.website_seed is the broker's website variant number — unique per
broker — from which the site derives its design and copy (trader app
src/site/content.ts, themes.ts). Distinct numbers give distinct sites, so
every broker is given its own: existing sub-brokers are numbered here in
signup order, later ones when their website is switched on, and "Shuffle
content" moves a broker to the next unused number.

users.website_template optionally pins the colour design ('light', 'dark',
'bold', 'minimal', 'soft', 'corporate'); NULL = from the variant number.

Revision ID: 0079
Revises: 0078
"""
from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS website_template VARCHAR(20);")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS website_seed INTEGER;")
    op.execute("""
        UPDATE users u SET website_seed = n.rn
          FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) AS rn
                  FROM users WHERE role = 'sub_admin') n
         WHERE u.id = n.id AND u.website_seed IS NULL;
    """)
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_users_website_seed "
        "ON users (website_seed) WHERE website_seed IS NOT NULL;"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ux_users_website_seed;")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS website_seed;")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS website_template;")
