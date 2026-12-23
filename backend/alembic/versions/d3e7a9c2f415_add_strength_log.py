"""add strength_log: sets told to the coach in chat, done without the watch

Revision ID: d3e7a9c2f415
Revises: b2d6f8a4c931
Create Date: 2026-11-24 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd3e7a9c2f415'
down_revision: Union[str, None] = 'b2d6f8a4c931'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'strength_log',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('date', sa.String(), nullable=False),
        sa.Column('exercise', sa.String(), nullable=False),
        sa.Column('sets', sa.JSON(), nullable=False),
        sa.Column('note', sa.Text()),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_strength_log_user_id', 'strength_log', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_strength_log_user_id', table_name='strength_log')
    op.drop_table('strength_log')
