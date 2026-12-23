"""add optional_sessions and athlete_profiles.optional_session_minutes

Short optional strength / mobility / cross-training sessions suggested under
the day's workout, and how long each athlete wants them to be.

Revision ID: f2c8d4e6a913
Revises: e5b9c3a7d210
Create Date: 2026-10-06 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f2c8d4e6a913'
down_revision: Union[str, None] = 'e5b9c3a7d210'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'optional_sessions',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('date', sa.String(), nullable=False),
        sa.Column('kind', sa.String(), nullable=False),
        sa.Column('title', sa.String(), nullable=True),
        sa.Column('minutes', sa.Integer(), nullable=True),
        sa.Column('rationale', sa.Text(), nullable=True),
        sa.Column('exercises', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(), nullable=False, server_default='suggested'),
        sa.Column('activity_id', sa.String(), nullable=True),
        sa.Column('garmin_workout_id', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_optional_sessions_user_id', 'optional_sessions', ['user_id'])
    op.add_column('athlete_profiles', sa.Column('optional_session_minutes', sa.Integer(),
                                                nullable=False, server_default='25'))


def downgrade() -> None:
    with op.batch_alter_table('athlete_profiles') as batch:
        batch.drop_column('optional_session_minutes')
    op.drop_index('ix_optional_sessions_user_id', 'optional_sessions')
    op.drop_table('optional_sessions')
