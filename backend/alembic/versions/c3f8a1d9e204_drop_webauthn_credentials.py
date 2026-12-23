"""drop webauthn_credentials

Auth moved from WebAuthn/passkeys to Google OAuth in 1f86a8a. The model, its
init_db() import, and the WEBAUTHN_* env vars were dropped in the same commit
as this migration; this removes the table itself. Guarded with has_table()
so it is a no-op on a database that never had it.

Revision ID: c3f8a1d9e204
Revises: b7c2e9d4f813
Create Date: 2026-09-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3f8a1d9e204'
down_revision: Union[str, None] = 'b7c2e9d4f813'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('webauthn_credentials'):
        op.drop_table('webauthn_credentials')


def downgrade() -> None:
    op.create_table(
        'webauthn_credentials',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('credential_id', sa.Text(), nullable=False),
        sa.Column('public_key', sa.Text(), nullable=False),
        sa.Column('sign_count', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.Column('last_used_at', sa.DateTime(), nullable=True),
        sa.Column('device_name', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('credential_id'),
    )
