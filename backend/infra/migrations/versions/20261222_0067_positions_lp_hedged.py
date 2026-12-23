"""Add positions.lp_hedged for A-book order routing.

True only when PrimeXM actually filled the position's opening order (true
STP). Closes are sent to PrimeXM if and only if the position is hedged, so
nothing is ever closed at the LP that was not opened there, whatever the
client's book type is at close time.

Default false: every existing position was booked internally.

Revision ID: 0067
Revises: 0066
"""
from alembic import op


revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE positions "
        "ADD COLUMN IF NOT EXISTS lp_hedged BOOLEAN NOT NULL DEFAULT FALSE;"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE positions DROP COLUMN IF EXISTS lp_hedged;")
