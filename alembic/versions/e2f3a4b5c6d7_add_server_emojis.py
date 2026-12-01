"""add server_emojis table

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-12-01 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e2f3a4b5c6d7'
down_revision: Union[str, Sequence[str], None] = 'd1e2f3a4b5c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'server_emojis',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('server_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=32), nullable=False),
        sa.Column('normalized_name', sa.String(length=32), nullable=False),
        sa.Column('image_url', sa.String(length=500), nullable=False),
        sa.Column('animated', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('created_by', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ['server_id'], ['servers.id'], name=op.f('fk_server_emojis_server_id_servers'), ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_server_emojis')),
    )
    op.create_index(op.f('ix_server_emojis_server_id'), 'server_emojis', ['server_id'], unique=False)
    op.create_index(
        'uq_server_emojis_server_id_normalized_name_active',
        'server_emojis',
        ['server_id', 'normalized_name'],
        unique=True,
        postgresql_where=sa.text('deleted_at IS NULL'),
    )


def downgrade() -> None:
    op.drop_index('uq_server_emojis_server_id_normalized_name_active', table_name='server_emojis')
    op.drop_index(op.f('ix_server_emojis_server_id'), table_name='server_emojis')
    op.drop_table('server_emojis')
