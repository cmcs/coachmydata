"""add mcp tokens

Settings → Claude Code: each athlete's token for /mcp.

Revision ID: c5d8f2a6e913
Revises: a9c4e1f7b302
Create Date: 2027-01-02 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c5d8f2a6e913'
down_revision: Union[str, None] = 'a9c4e1f7b302'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'mcp_tokens',
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), primary_key=True),
        sa.Column('token_hash', sa.String(), nullable=False, unique=True),
        sa.Column('password', sa.String()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('last_used_at', sa.DateTime()),
    )


def downgrade() -> None:
    op.drop_table('mcp_tokens')
