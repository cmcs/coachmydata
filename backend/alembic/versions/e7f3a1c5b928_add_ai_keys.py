"""add ai_keys

Settings → AI keys: Claude and Gemini keys entered in the app, encrypted.

Revision ID: e7f3a1c5b928
Revises: d4b7e9c2a610
Create Date: 2026-12-31 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e7f3a1c5b928'
down_revision: Union[str, None] = 'd4b7e9c2a610'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ai_keys',
        sa.Column('name', sa.String(), primary_key=True),
        sa.Column('key_encrypted', sa.String(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table('ai_keys')
