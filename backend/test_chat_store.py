"""
Tests for chat_store — saved coach chats and how they replay to the LLM.
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import chat_store
from models import Conversation, Message

NOW = datetime(2026, 10, 5, 9, 30)

TRANSCRIPT = [
    {'role': 'assistant', 'content': [
        {'type': 'thinking', 'thinking': '', 'signature': 'sig'},
        {'type': 'tool_use', 'id': 'tu_1', 'name': 'garmin_activities', 'input': {}},
    ]},
    {'role': 'user', 'content': [
        {'type': 'tool_result', 'tool_use_id': 'tu_1', 'content': '{"runs": []}'},
    ]},
    {'role': 'assistant', 'content': [{'type': 'text', 'text': 'No runs this week.'}]},
]


@pytest.fixture
def db():
    from database import Base
    import models  # noqa: F401 — registers model classes on Base.metadata

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _exchange(db, conversation, question, answer, now, transcript=None):
    response = {'usage': {'model': 'claude-opus-5-5', 'cost_usd': 0.01}}
    if transcript:
        response['transcript'] = transcript
    chat_store.save_exchange(db, conversation, 'user_1', question, response, answer,
                             'premium', now=now)
    db.commit()


class TestResolveConversation:
    def test_new_chat_is_not_added_until_saved(self, db):
        # Adding it early would hold SQLite's write lock through the LLM call
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        assert conversation.id.startswith('conv_')
        assert db.query(Conversation).count() == 0

        _exchange(db, conversation, 'Hi', 'Hello', NOW)
        assert db.query(Conversation).count() == 1

    def test_continues_todays_chat(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Hi', 'Hello', NOW)

        later = NOW + timedelta(hours=3)
        assert chat_store.resolve_conversation(db, 'user_1', conversation.id, now=later).id == conversation.id

    def test_continues_across_midnight(self, db):
        # 23:46 -> 00:22 started a new chat under the old same-day rule (19-20 Nov 2026)
        late = datetime(2026, 11, 19, 23, 46)
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=late)
        _exchange(db, conversation, 'Hi', 'Hello', late)

        after_midnight = datetime(2026, 11, 20, 0, 22)
        assert chat_store.resolve_conversation(db, 'user_1', conversation.id, now=after_midnight).id == conversation.id

    def test_idle_chat_starts_fresh(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Hi', 'Hello', NOW)

        later = NOW + timedelta(hours=12)
        assert chat_store.resolve_conversation(db, 'user_1', conversation.id, now=later).id != conversation.id

    def test_window_counts_from_the_last_message(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Hi', 'Hello', NOW)
        _exchange(db, conversation, 'Again', 'Hello again', NOW + timedelta(hours=10))

        later = NOW + timedelta(hours=20)
        assert chat_store.resolve_conversation(db, 'user_1', conversation.id, now=later).id == conversation.id

    def test_another_users_chat_is_not_reachable(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Hi', 'Hello', NOW)

        assert chat_store.resolve_conversation(db, 'user_2', conversation.id, now=NOW).id != conversation.id


class TestCurrentConversation:
    def test_latest_current_chat(self, db):
        first = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, first, 'Hi', 'Hello', NOW)
        second = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, second, 'Again', 'Hello again', NOW + timedelta(minutes=5))

        assert chat_store.current_conversation(db, 'user_1', now=NOW + timedelta(hours=1)).id == second.id

    def test_none_once_idle_for_12_hours(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Hi', 'Hello', NOW)

        assert chat_store.current_conversation(db, 'user_1', now=NOW + timedelta(hours=11)).id == conversation.id
        assert chat_store.current_conversation(db, 'user_1', now=NOW + timedelta(hours=12)) is None


class TestHistory:
    def test_replays_saved_transcript_verbatim(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Runs this week?', 'No runs this week.', NOW, TRANSCRIPT)

        history = chat_store.llm_history(db, conversation, use_transcripts=True)
        assert history == [{'role': 'user', 'content': [{'text': 'Runs this week?'}]}, *TRANSCRIPT]

    def test_text_only_without_transcripts(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Runs this week?', 'No runs this week.', NOW, TRANSCRIPT)

        history = chat_store.llm_history(db, conversation, use_transcripts=False)
        assert history == [
            {'role': 'user', 'content': [{'text': 'Runs this week?'}]},
            {'role': 'assistant', 'content': [{'text': 'No runs this week.'}]},
        ]

    def test_exchange_without_transcript_falls_back_to_text(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Q1', 'A1', NOW)
        _exchange(db, conversation, 'Q2', 'No runs this week.', NOW + timedelta(minutes=1), TRANSCRIPT)

        history = chat_store.llm_history(db, conversation, use_transcripts=True)
        assert history[:2] == [
            {'role': 'user', 'content': [{'text': 'Q1'}]},
            {'role': 'assistant', 'content': [{'text': 'A1'}]},
        ]
        assert history[3:] == TRANSCRIPT

    def test_display_keeps_order_model_and_cost(self, db):
        conversation = chat_store.resolve_conversation(db, 'user_1', None, now=NOW)
        _exchange(db, conversation, 'Q1', 'A1', NOW)

        assert chat_store.display_messages(db, conversation) == [
            {'role': 'user', 'content': 'Q1', 'mode': None, 'model': None, 'cost': None},
            {'role': 'assistant', 'content': 'A1', 'mode': 'premium',
             'model': 'claude-opus-5-5', 'cost': 0.01},
        ]
        assert db.query(Conversation).one().title == 'Q1'
        assert db.query(Message).count() == 2
