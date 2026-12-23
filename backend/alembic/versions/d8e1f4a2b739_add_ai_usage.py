"""add ai_usage: one row per model call with its estimated cost

Backfills chat replies from messages.meta.usage, which is all that was
recorded before this table existed (plans, goal checks, optional sessions,
food estimates and workout feedback were never costed).

Revision ID: d8e1f4a2b739
Revises: c7d2a4e8f163
Create Date: 2026-11-22 10:00:00.000000

"""
import json
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd8e1f4a2b739'
down_revision: Union[str, None] = 'c7d2a4e8f163'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ai_usage',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('feature', sa.String(), nullable=False),
        sa.Column('via', sa.String(), nullable=True),
        sa.Column('ref_id', sa.String(), nullable=True),
        sa.Column('detail', sa.String(), nullable=True),
        sa.Column('provider', sa.String(), nullable=True),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('input_tokens', sa.Integer(), default=0),
        sa.Column('output_tokens', sa.Integer(), default=0),
        sa.Column('cache_read_tokens', sa.Integer(), default=0),
        sa.Column('cache_write_tokens', sa.Integer(), default=0),
        sa.Column('cost_usd', sa.Float(), default=0.0),
        sa.Column('iterations', sa.Integer(), default=0),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('outcome', sa.String(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
    )
    op.create_index('ix_ai_usage_created_at', 'ai_usage', ['created_at'])
    op.create_index('ix_ai_usage_user_id', 'ai_usage', ['user_id'])

    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT user_id, conversation_id, meta, timestamp FROM messages WHERE role = 'assistant'"
    )).fetchall()
    insert = sa.text(
        "INSERT INTO ai_usage (id, created_at, user_id, feature, ref_id, detail, provider, model,"
        " input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, outcome)"
        " VALUES (:id, :created_at, :user_id, 'chat', :ref_id, :detail, :provider, :model,"
        " :input_tokens, :output_tokens, :cache_read_tokens, :cache_write_tokens, :cost_usd, 'ok')"
    )
    for user_id, conversation_id, meta, ts in rows:
        meta = json.loads(meta) if isinstance(meta, str) else (meta or {})
        usage = meta.get('usage') or {}
        if not usage.get('model'):
            continue
        model = usage['model']
        conn.execute(insert, {
            'id': f'ai_{uuid.uuid4().hex[:12]}', 'created_at': ts, 'user_id': user_id,
            'ref_id': conversation_id, 'detail': meta.get('mode'),
            'provider': 'gemini' if model.startswith('gemini') else 'anthropic', 'model': model,
            'input_tokens': usage.get('input_tokens') or 0,
            'output_tokens': usage.get('output_tokens') or 0,
            'cache_read_tokens': usage.get('cache_read_tokens') or 0,
            'cache_write_tokens': usage.get('cache_write_tokens') or 0,
            'cost_usd': usage.get('cost_usd') or 0.0,
        })


def downgrade() -> None:
    op.drop_index('ix_ai_usage_user_id', table_name='ai_usage')
    op.drop_index('ix_ai_usage_created_at', table_name='ai_usage')
    op.drop_table('ai_usage')
