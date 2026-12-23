"""add exercise_guides: how to do each exercise, for the optional session card

Revision ID: c5e9a1d7f342
Revises: a4c8e2f6b193
Create Date: 2026-11-22 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c5e9a1d7f342'
down_revision: Union[str, None] = 'a4c8e2f6b193'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'exercise_guides',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('name', sa.String(), nullable=False, unique=True),
        sa.Column('cues', sa.JSON()),
        sa.Column('watch_for', sa.Text()),
        sa.Column('library_key', sa.String()),
        sa.Column('variant_note', sa.Text()),
        sa.Column('images', sa.JSON()),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table('exercise_guides')
