"""add workout skip fields and plan_adjustments

Lets the athlete skip a session deliberately (distinct from a missed one) and
lets the coach reschedule mid-plan, with every agreed change logged.

Revision ID: d4a7e2c1b958
Revises: c3f8a1d9e204
Create Date: 2026-09-22 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd4a7e2c1b958'
down_revision: Union[str, None] = 'c3f8a1d9e204'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('training_workouts', sa.Column('skipped', sa.Boolean(), nullable=False,
                                                 server_default=sa.false()))
    op.add_column('training_workouts', sa.Column('skipped_reason', sa.Text(), nullable=True))
    op.add_column('training_workouts', sa.Column('adjustment_note', sa.Text(), nullable=True))
    op.create_table(
        'plan_adjustments',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('plan_id', sa.String(), sa.ForeignKey('training_plans.id'), nullable=False),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('kind', sa.String(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('changes', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_plan_adjustments_plan_id', 'plan_adjustments', ['plan_id'])


def downgrade() -> None:
    op.drop_index('ix_plan_adjustments_plan_id', table_name='plan_adjustments')
    op.drop_table('plan_adjustments')
    with op.batch_alter_table('training_workouts') as batch:
        batch.drop_column('adjustment_note')
        batch.drop_column('skipped_reason')
        batch.drop_column('skipped')
