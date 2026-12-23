"""add athlete_profiles.shoes_json and activity_shoes

The Speed / Long run / General shoes chosen in Settings, and the shoe Garmin
has on each run (shoes.py).

Revision ID: e6c1b8d4f527
Revises: d3e7a9c2f415
Create Date: 2026-12-03 14:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e6c1b8d4f527'
down_revision: Union[str, None] = 'd3e7a9c2f415'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('athlete_profiles', sa.Column('shoes_json', sa.JSON()))
    op.create_table(
        'activity_shoes',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('activity_id', sa.BigInteger(), nullable=False),
        sa.Column('shoes', sa.JSON(), nullable=False),
        sa.Column('handled', sa.Boolean(), nullable=False, server_default='0'),
        sa.UniqueConstraint('user_id', 'activity_id'),
    )
    op.create_index('ix_activity_shoes_user_id', 'activity_shoes', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_activity_shoes_user_id', table_name='activity_shoes')
    op.drop_table('activity_shoes')
    op.drop_column('athlete_profiles', 'shoes_json')
