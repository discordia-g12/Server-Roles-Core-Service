"""add server boost level and vanity invite

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
Create Date: 2026-11-27 00:00:00.000000

Nivel de boost del servidor (lo decide Payments y llega por payments.events) y la invitación propia del nivel 3
(ADR-001 de Payments §2.10).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c0d1e2f3a4b5"
down_revision: str | Sequence[str] | None = "b9c0d1e2f3a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("servers", sa.Column("boost_level", sa.SmallInteger(), server_default="0", nullable=False))
    op.add_column("servers", sa.Column("boost_level_updated_at", sa.DateTime(), nullable=True))
    op.add_column("servers", sa.Column("vanity_invite_code", sa.String(length=16), nullable=True))
    op.create_check_constraint(op.f("ck_servers_boost_level_valid"), "servers", "boost_level BETWEEN 0 AND 3")

    op.add_column(
        "server_invites", sa.Column("is_vanity", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    # A lo sumo una invitación propia por servidor
    op.create_index(
        "uq_server_invites_vanity_server_id",
        "server_invites",
        ["server_id"],
        unique=True,
        postgresql_where=sa.text("is_vanity"),
    )


def downgrade() -> None:
    op.drop_index("uq_server_invites_vanity_server_id", table_name="server_invites")
    op.drop_column("server_invites", "is_vanity")
    op.drop_constraint(op.f("ck_servers_boost_level_valid"), "servers", type_="check")
    op.drop_column("servers", "vanity_invite_code")
    op.drop_column("servers", "boost_level_updated_at")
    op.drop_column("servers", "boost_level")
