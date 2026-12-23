"""re-cost ai_usage rows logged under a dated model ID

The API answers Haiku 4.5 calls as claude-haiku-4-5-20251001, which missed
the claude-haiku-4-5 price, so those calls were logged at $0. Re-price every
uncosted row from its saved token counts now that dated IDs are matched
(anthropic_client.price_for).

Revision ID: a7d2c9e4b186
Revises: e6c1b8d4f527
Create Date: 2026-12-13 10:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a7d2c9e4b186'
down_revision: Union[str, None] = 'e6c1b8d4f527'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from anthropic_client import cost_of

    conn = op.get_bind()
    rows = conn.execute(sa.text(
        """SELECT id, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens
           FROM ai_usage WHERE (cost_usd IS NULL OR cost_usd = 0) AND model LIKE 'claude-%'"""
    )).fetchall()
    for row_id, model, inp, out, cread, cwrite in rows:
        cost = cost_of(model, inp, out, cread, cwrite)
        if cost:
            conn.execute(sa.text('UPDATE ai_usage SET cost_usd = :c WHERE id = :id'),
                         {'c': cost, 'id': row_id})


def downgrade() -> None:
    # The $0 was the bug; nothing to restore
    pass
