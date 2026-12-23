"""ai_usage.effort: the effort level each model call was sent with

Revision ID: c8f2a5d7e014
Revises: b4e8f1a6c392
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c8f2a5d7e014'
down_revision: Union[str, None] = 'b4e8f1a6c392'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('ai_usage', sa.Column('effort', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('ai_usage', 'effort')
