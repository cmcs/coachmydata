"""add activity_reports and activity_weather.hours

activity_reports keeps the coaching report made in the activity view, so
reopening an activity shows it instead of paying for a new one.
activity_weather.hours holds the hourly weather across an activity (the
same Open-Meteo request already fetched the whole day); existing rows get it
the first time their activity is opened.

Revision ID: a4c8e2f6b193
Revises: b7d2e9f4a861
Create Date: 2026-11-22 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a4c8e2f6b193'
down_revision: Union[str, None] = 'b7d2e9f4a861'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'activity_reports',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('activity_id', sa.String(), nullable=False),
        sa.Column('report', sa.JSON(), nullable=False),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_activity_reports_user_id', 'activity_reports', ['user_id'])
    op.create_index('ix_activity_reports_user_activity', 'activity_reports',
                    ['user_id', 'activity_id'], unique=True)
    with op.batch_alter_table('activity_weather') as batch:
        batch.add_column(sa.Column('hours', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('activity_weather') as batch:
        batch.drop_column('hours')
    op.drop_index('ix_activity_reports_user_activity', 'activity_reports')
    op.drop_index('ix_activity_reports_user_id', 'activity_reports')
    op.drop_table('activity_reports')
