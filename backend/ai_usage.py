"""
AI usage log: one `ai_usage` row per model call, with who it was for, which
feature made it, its tokens, its estimated cost and whether it worked.

Callers say what a call is for with `tagged(feature, user_id)` around it; the
clients record the call when it ends (`record`). Tags nest: a plan built from
the chat is logged as 'plan' (with via='chat'), not folded into the chat
reply's cost, and it keeps the outer user when the inner tag names none.

Costs are estimates from PRICES in anthropic_client.py; the Anthropic Console
is the bill. Recording never breaks the feature: a failed write is logged and
dropped.
"""
import contextvars
import logging
import time
from contextlib import contextmanager

log = logging.getLogger(__name__)

# Features, as stored in ai_usage.feature
CHAT = 'chat'
PLAN = 'plan'                    # new plan or rebuild (plan_generator)
GOAL_CHECK = 'goal_check'        # goal feasibility verdict
OPTIONAL_SESSION = 'optional_session'
FOOD = 'food'                    # food / label / meal estimates
WORKOUT_FEEDBACK = 'workout_feedback'
ACTIVITY_REPORT = 'activity_report'  # the chat's activity_coaching_report tool
EXERCISE_GUIDE = 'exercise_guide'  # how-to cues for an exercise name (exercise_guide.py)
CLAUDE_CODE = 'claude_code'      # only ever `via`: a tool Claude Code ran (mcp_server.py)

_tag = contextvars.ContextVar('ai_usage_tag', default={})


@contextmanager
def tagged(feature, user_id=None, ref_id=None, detail=None):
    """Attribute model calls made inside the block to this feature and user"""
    outer = _tag.get()
    tag = {
        'feature': feature,
        'user_id': user_id or outer.get('user_id'),
        'ref_id': ref_id,
        'detail': detail,
        'via': outer.get('feature'),
    }
    token = _tag.set(tag)
    try:
        yield tag
    finally:
        _tag.reset(token)


def set_ref(ref_id):
    """Name what the current tagged block produced (e.g. a plan id) once known.
    Applies to calls recorded after this point."""
    tag = _tag.get()
    if tag:
        tag['ref_id'] = ref_id


class CallTimer:
    """Times one converse_with_tool_handler call and records it on exit,
    whatever way it ends"""

    def __init__(self, provider, usage):
        self.provider = provider
        self.usage = usage
        self.outcome = 'error'
        self.error = None
        self.iterations = 0

    def __enter__(self):
        self.start = time.monotonic()
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is not None:
            from llm_client import ResponseTruncated
            self.outcome = 'truncated' if isinstance(exc, ResponseTruncated) else 'error'
            self.error = f'{exc_type.__name__}: {exc}'[:500]
        record(self.provider, self.usage, self.outcome,
               int((time.monotonic() - self.start) * 1000), self.iterations, self.error)
        return False


def record(provider, usage, outcome, duration_ms, iterations=0, error=None):
    tag = _tag.get()
    try:
        from database import SessionLocal
        from models import AIUsage
        db = SessionLocal()
        try:
            db.add(AIUsage(
                user_id=tag.get('user_id'),
                feature=tag.get('feature') or 'untagged',
                via=tag.get('via'),
                ref_id=tag.get('ref_id'),
                detail=tag.get('detail'),
                provider=provider,
                model=usage.get('model'),
                effort=usage.get('effort'),
                input_tokens=usage.get('input_tokens') or 0,
                output_tokens=usage.get('output_tokens') or 0,
                cache_read_tokens=usage.get('cache_read_tokens') or 0,
                cache_write_tokens=usage.get('cache_write_tokens') or 0,
                cost_usd=usage.get('cost_usd') or 0.0,
                iterations=iterations,
                duration_ms=duration_ms,
                outcome=outcome,
                error=error,
            ))
            db.commit()
        finally:
            db.close()
    except Exception as e:  # never let bookkeeping break the feature
        log.warning('Could not record AI usage: %s', e)
