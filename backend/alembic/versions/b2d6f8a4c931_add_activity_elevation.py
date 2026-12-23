"""add activity_elevation: climb and descent from the terrain under the route

Revision ID: b2d6f8a4c931
Revises: c5e9a1d7f342
Create Date: 2026-11-22 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b2d6f8a4c931'
down_revision: Union[str, None] = 'c5e9a1d7f342'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'activity_elevation',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('activity_id', sa.BigInteger(), nullable=False),
        sa.Column('gain_m', sa.Float()),
        sa.Column('loss_m', sa.Float()),
        sa.Column('min_m', sa.Float()),
        sa.Column('max_m', sa.Float()),
        sa.Column('samples', sa.Integer()),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('fetched_at', sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint('user_id', 'activity_id'),
    )
    op.create_index('ix_activity_elevation_user_id', 'activity_elevation', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_activity_elevation_user_id', table_name='activity_elevation')
    op.drop_table('activity_elevation')
