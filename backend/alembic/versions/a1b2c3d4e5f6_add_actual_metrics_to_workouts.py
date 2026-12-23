"""add actual metrics to training_workouts

Revision ID: a1b2c3d4e5f6
Revises: ebaace616d9e
Create Date: 2026-09-03 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, None] = 'ebaace616d9e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('training_workouts', sa.Column('actual_distance_km', sa.Float(), nullable=True))
    op.add_column('training_workouts', sa.Column('actual_avg_pace', sa.String(), nullable=True))
    op.add_column('training_workouts', sa.Column('actual_avg_hr', sa.Integer(), nullable=True))
    op.add_column('training_workouts', sa.Column('actual_duration', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('training_workouts', 'actual_duration')
    op.drop_column('training_workouts', 'actual_avg_hr')
    op.drop_column('training_workouts', 'actual_avg_pace')
    op.drop_column('training_workouts', 'actual_distance_km')
