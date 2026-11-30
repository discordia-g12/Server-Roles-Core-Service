"""add server_banned_words table

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
Create Date: 2026-11-28 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c0d1e2f3a4b5'
down_revision: Union[str, Sequence[str], None] = 'b9c0d1e2f3a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'server_banned_words',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('server_id', sa.UUID(), nullable=False),
        sa.Column('word', sa.String(length=100), nullable=False),
        sa.Column('normalized_word', sa.String(length=100), nullable=False),
        sa.Column('created_by', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['server_id'],
            ['servers.id'],
            name=op.f('fk_server_banned_words_server_id_servers'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_server_banned_words')),
        sa.UniqueConstraint(
            'server_id', 'normalized_word', name='uq_server_banned_words_server_id_normalized_word'
        ),
    )
    op.create_index(op.f('ix_server_banned_words_server_id'), 'server_banned_words', ['server_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_server_banned_words_server_id'), table_name='server_banned_words')
    op.drop_table('server_banned_words')
