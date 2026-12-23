"""add structured_steps to training_workouts

Canonical step list written by the plan generator, used to build the Garmin
workout payload without re-parsing the free-text description.

Revision ID: b7c2e9d4f813
Revises: a1b2c3d4e5f6
Create Date: 2026-09-20 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b7c2e9d4f813'
down_revision: Union[str, None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('training_workouts', sa.Column('structured_steps', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('training_workouts', 'structured_steps')
