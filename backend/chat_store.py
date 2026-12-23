"""
Saved coach chats — one Conversation per chat, a user + assistant Message per exchange

A chat continues while its last message is under CHAT_IDLE_LIMIT old, so a
late-night chat survives midnight and an overnight pause. Past that it starts
fresh: the coaching prompt carries today's date, and a long-running chat would
re-send ever more history (and stale readiness/plan data) on every turn.

When the LLM client keeps transcripts (the Claude API client), the assistant
Message's meta holds the exchange's full native transcript — thinking, tool
calls and tool results — and later turns replay it verbatim so follow-ups can
reuse data the coach already fetched. Exchanges without one (other providers,
refusals, runaway tool loops) replay as plain text.
"""
from datetime import datetime, timedelta

from models import Conversation, Message, generate_id

TITLE_LENGTH = 60

# Measured from the chat's last message, so it slides while the chat is in use
CHAT_IDLE_LIMIT = timedelta(hours=12)


def _is_current(conversation, now):
    last = conversation.last_message_at or conversation.started_at
    return last is not None and now - last < CHAT_IDLE_LIMIT


def current_conversation(db, user_id, now=None):
    """This user's most recent chat if it's still current, or None"""
    now = now or datetime.now()
    latest = (db.query(Conversation)
              .filter(Conversation.user_id == user_id)
              .order_by(Conversation.last_message_at.desc())
              .first())
    return latest if latest and _is_current(latest, now) else None


def resolve_conversation(db, user_id, conversation_id, now=None):
    """The chat a new message belongs to: the requested one if it's this user's
    and still current, otherwise a new one.

    A new one isn't added to the session until save_exchange: flushing it now
    would hold SQLite's write lock through the whole LLM call, and the coach's
    plan tools write through their own sessions during that call."""
    now = now or datetime.now()
    if conversation_id:
        conversation = (db.query(Conversation)
                        .filter(Conversation.id == conversation_id,
                                Conversation.user_id == user_id)
                        .first())
        if conversation and _is_current(conversation, now):
            return conversation
    return Conversation(id=generate_id('conv'), user_id=user_id, last_message_at=now)


def _messages(db, conversation):
    return (db.query(Message)
            .filter(Message.conversation_id == conversation.id)
            .order_by(Message.timestamp)
            .all())


def llm_history(db, conversation, use_transcripts):
    """Prior turns as LLM messages — native transcripts where saved and wanted,
    Bedrock-style text otherwise"""
    history = []
    for msg in _messages(db, conversation):
        transcript = (msg.meta or {}).get('transcript') if use_transcripts else None
        if msg.role == 'user':
            history.append({'role': 'user', 'content': [{'text': msg.content}]})
        elif transcript:
            history.extend(transcript)
        else:
            history.append({'role': 'assistant', 'content': [{'text': msg.content}]})
    return history


def display_messages(db, conversation):
    """What the chat drawer shows: text plus the per-reply model and cost"""
    shown = []
    for msg in _messages(db, conversation):
        usage = (msg.meta or {}).get('usage') or {}
        shown.append({
            'role': msg.role,
            'content': msg.content,
            'mode': (msg.meta or {}).get('mode'),
            'model': usage.get('model'),
            'cost': usage.get('cost_usd'),
        })
    return shown


def save_exchange(db, conversation, user_id, user_text, response, response_text, mode, now=None):
    """Record one question and answer; the caller commits"""
    now = now or datetime.now()
    db.add(conversation)  # no-op if already persisted
    db.add(Message(conversation_id=conversation.id, user_id=user_id,
                   role='user', content=user_text, timestamp=now))
    meta = {'mode': mode, 'usage': response.get('usage')}
    if response.get('transcript'):
        meta['transcript'] = response['transcript']
    # A microsecond after the question so the pair sorts in order (ids are random)
    db.add(Message(conversation_id=conversation.id, user_id=user_id,
                   role='assistant', content=response_text, meta=meta,
                   timestamp=now + timedelta(microseconds=1)))
    conversation.last_message_at = now
    if not conversation.title:
        conversation.title = user_text[:TITLE_LENGTH]
