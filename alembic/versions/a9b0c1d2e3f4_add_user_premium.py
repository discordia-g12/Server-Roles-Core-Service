"""add user premium

Revision ID: a9b0c1d2e3f4
Revises: e2f3a4b5c6d7
Create Date: 2026-12-07 00:00:00.000000

Hasta cuándo cada usuario tiene Premium. Lo decide Payments y llega por payments.events (ADR-011 de Payments).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a9b0c1d2e3f4"
down_revision: str | Sequence[str] | None = "e2f3a4b5c6d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_premium",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("premium_until", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_premium")),
    )


def downgrade() -> None:
    op.drop_table("user_premium")
