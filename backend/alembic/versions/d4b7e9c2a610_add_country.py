"""add athlete_profiles.country

Where the athlete lives, in their own words, so food estimates and coaching
assume the right products, portions and weather. Empty means none is assumed.

Revision ID: d4b7e9c2a610
Revises: c8f2a5d7e014
Create Date: 2026-12-24 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd4b7e9c2a610'
down_revision: Union[str, None] = 'c8f2a5d7e014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('athlete_profiles', sa.Column('country', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('athlete_profiles') as batch:
        batch.drop_column('country')
