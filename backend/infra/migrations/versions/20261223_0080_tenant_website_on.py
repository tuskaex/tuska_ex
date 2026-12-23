"""Every sub-broker has their website switched on.

The website used to start switched off, so a new broker's domain opened on
the login page until an admin found the switch in the Website panel. That
kept happening (tuskaex.live, then tradersx.us). New brokers are now created
with it on (sub_admin_service.create_sub_admin); this turns it on for the
brokers created before that, and numbers the ones created after 0083 that
never got a website variant.

Revision ID: 0080
Revises: 0079
"""
from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE users u SET website_seed = m.top + n.rn
          FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) AS rn
                  FROM users WHERE role = 'sub_admin' AND website_seed IS NULL) n,
               (SELECT COALESCE(MAX(website_seed), 0) AS top FROM users) m
         WHERE u.id = n.id;
    """)
    op.execute("UPDATE users SET website_enabled = TRUE WHERE role = 'sub_admin' AND website_enabled = FALSE;")


def downgrade() -> None:
    # Which brokers had it off before is not recorded; leave the websites on.
    pass
