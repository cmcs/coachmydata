"""add optional_sessions.checked, skip_reason and analysis

The athlete ticks off each exercise of an optional session (all ticked marks
it done without a Garmin activity), can say why they skipped one, and gets a
short note from the coach once everything is ticked.

Revision ID: b7d2e9f4a861
Revises: f1b6d3a9c204
Create Date: 2026-11-22 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b7d2e9f4a861'
down_revision: Union[str, None] = 'f1b6d3a9c204'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('optional_sessions') as batch:
        batch.add_column(sa.Column('checked', sa.JSON(), nullable=True))
        batch.add_column(sa.Column('skip_reason', sa.String(), nullable=True))
        batch.add_column(sa.Column('analysis', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('optional_sessions') as batch:
        batch.drop_column('analysis')
        batch.drop_column('skip_reason')
        batch.drop_column('checked')
