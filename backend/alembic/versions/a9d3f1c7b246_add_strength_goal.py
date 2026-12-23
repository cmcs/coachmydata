"""add athlete_profiles.strength_goal

What the athlete's optional strength sessions build towards, in their own
words (e.g. "5 strict chin-ups"). Empty means no goal.

Revision ID: a9d3f1c7b246
Revises: f2c8d4e6a913
Create Date: 2026-10-26 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a9d3f1c7b246'
down_revision: Union[str, None] = 'f2c8d4e6a913'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('athlete_profiles', sa.Column('strength_goal', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('athlete_profiles') as batch:
        batch.drop_column('strength_goal')
