"""ai_usage: every model call is logged with its feature, user and cost"""
import types

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import ai_usage
import database
from database import Base
from models import AIUsage, User
from llm_client import ResponseTruncated

pytestmark = pytest.mark.records_usage


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    s = Session()
    s.add(User(id='u1', email='a@example.com', name='A'))
    s.commit()
    yield s
    s.close()


class _Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def model_dump(self, **_):
        return {k: v for k, v in self.__dict__.items()}


def _response(stop_reason='end_turn', text='hi', model='claude-sonnet-5-5'):
    return types.SimpleNamespace(
        model=model, stop_reason=stop_reason,
        content=[_Block(type='text', text=text)],
        usage=types.SimpleNamespace(input_tokens=1000, output_tokens=500,
                                    cache_read_input_tokens=2000, cache_creation_input_tokens=0),
    )


def _client(*responses):
    from anthropic_client import AnthropicClient
    client = AnthropicClient.__new__(AnthropicClient)
    client.model_id = 'claude-sonnet-5-5'
    queue = list(responses)

    class _Stream:
        def __enter__(self):
            return types.SimpleNamespace(get_final_message=lambda: queue.pop(0))

        def __exit__(self, *a):
            return False

    client.client = types.SimpleNamespace(beta=types.SimpleNamespace(
        messages=types.SimpleNamespace(stream=lambda **kw: _Stream())))
    return client


def _ask(client):
    return client.converse_with_tool_handler(
        [{'role': 'user', 'content': [{'text': 'hello'}]}], [], None, model_id='claude-sonnet-5-5')


def test_records_a_tagged_call_with_its_cost(db):
    with ai_usage.tagged(ai_usage.OPTIONAL_SESSION, 'u1', detail='x'):
        _ask(_client(_response()))
    row = db.query(AIUsage).one()
    assert (row.feature, row.user_id, row.detail, row.outcome) == ('optional_session', 'u1', 'x', 'ok')
    assert (row.provider, row.model, row.iterations) == ('anthropic', 'claude-sonnet-5-5', 1)
    assert (row.input_tokens, row.output_tokens, row.cache_read_tokens) == (1000, 500, 2000)
    # Sonnet 5.5: $2 in, $10 out, $0.10 cache read per million
    assert row.cost_usd == pytest.approx((1000 * 2 + 500 * 10 + 2000 * 0.1) / 1e6)
    assert row.duration_ms is not None


def test_a_dated_model_id_is_priced_as_its_model(db):
    # The API answers Haiku 4.5 calls as claude-haiku-4-5-20251001
    with ai_usage.tagged(ai_usage.WORKOUT_FEEDBACK, 'u1'):
        _ask(_client(_response(model='claude-haiku-4-5-20251001')))
    row = db.query(AIUsage).one()
    # Haiku 4.5: $1 in, $5 out, $0.10 cache read per million
    assert row.cost_usd == pytest.approx((1000 * 1 + 500 * 5 + 2000 * 0.1) / 1e6)


def test_haiku_5_5_gets_room_to_think(db):
    from anthropic_client import AnthropicClient, THINKING_HEADROOM, cost_of
    client = AnthropicClient.__new__(AnthropicClient)
    sent = {}

    class _Stream:
        def __enter__(self):
            return types.SimpleNamespace(get_final_message=lambda: _response(model='claude-haiku-5-5'))

        def __exit__(self, *a):
            return False

    def stream(**kw):
        sent.update(kw)
        return _Stream()
    client.client = types.SimpleNamespace(beta=types.SimpleNamespace(
        messages=types.SimpleNamespace(stream=stream)))
    out = client.converse_with_tool_handler(
        [{'role': 'user', 'content': [{'text': 'hi'}]}], [], None,
        max_tokens=180, model_id='claude-haiku-5-5')
    assert sent['max_tokens'] == 180 + THINKING_HEADROOM
    assert sent['output_config'] == {'effort': 'low'}
    # Haiku 5.5: $0.10 in, $0.50 out, $0.01 cache read per million
    assert out['usage']['cost_usd'] == pytest.approx((1000 * 0.1 + 500 * 0.5 + 2000 * 0.01) / 1e6)
    assert cost_of('claude-nonexistent', 1, 1, 0, 0) is None


def test_every_model_the_app_picks_is_priced_and_has_an_effort():
    # A new model without these runs at its own default effort and costs nothing in the log
    from anthropic_client import CHAT_MODES, EFFORT, FALLBACK_MODELS, PRICES, AnthropicClient
    client = AnthropicClient()
    for model in {*CHAT_MODES.values(), client.model_id, client.model_lite}:
        assert model in PRICES and model in EFFORT, model
    # Without the thinking-binding setting an edited prompt fails a saved chat with a 400
    assert set(CHAT_MODES.values()) <= set(FALLBACK_MODELS)


def test_records_the_effort_sent(db):
    client = _client(_response(model='claude-opus-5-6'), _response())
    client.converse_with_tool_handler([{'role': 'user', 'content': [{'text': 'hi'}]}], [], None,
                                      model_id='claude-opus-5-6')
    _ask(client)  # 5.5 isn't in EFFORT: sent without one
    assert {r.model: r.effort for r in db.query(AIUsage)} == {
        'claude-opus-5-6': 'medium', 'claude-sonnet-5-5': None}


def test_a_tool_use_stop_without_a_tool_call_finishes_instead_of_sending_an_empty_turn(db):
    # Seen in prod: stop_reason tool_use, no tool_use block; an empty tool-results
    # turn on the next request is a 400
    client = _client(_response(stop_reason='tool_use', text='{"kind": "mobility"}'),
                     _response(text='never asked for'))
    out = _ask(client)
    assert out['content'] == [{'text': '{"kind": "mobility"}'}]
    row = db.query(AIUsage).one()
    assert (row.outcome, row.iterations) == ('ok', 1)


def test_a_truncated_call_is_recorded_with_what_it_cost(db):
    with ai_usage.tagged(ai_usage.PLAN, 'u1'):
        with pytest.raises(ResponseTruncated):
            _ask(_client(_response(stop_reason='max_tokens')))
    row = db.query(AIUsage).one()
    assert row.outcome == 'truncated'
    assert row.cost_usd > 0 and 'ResponseTruncated' in row.error


def test_nested_tag_keeps_the_user_and_notes_the_outer_feature(db):
    with ai_usage.tagged(ai_usage.CHAT, 'u1'):
        with ai_usage.tagged(ai_usage.PLAN, detail='rebuild'):
            ai_usage.set_ref('goal_1')
            _ask(_client(_response()))
        _ask(_client(_response()))
    plan, chat = sorted(db.query(AIUsage).all(), key=lambda r: r.feature != 'plan')
    assert (plan.feature, plan.user_id, plan.via, plan.ref_id) == ('plan', 'u1', 'chat', 'goal_1')
    assert (chat.feature, chat.via) == ('chat', None)


def test_an_untagged_call_is_still_recorded(db):
    _ask(_client(_response()))
    row = db.query(AIUsage).one()
    assert (row.feature, row.user_id) == ('untagged', None)


def test_a_failed_write_never_breaks_the_call(monkeypatch):
    def broken():
        raise RuntimeError('db down')
    monkeypatch.setattr(database, 'SessionLocal', broken)
    assert _ask(_client(_response()))['content'] == [{'text': 'hi'}]


# --- summary and GET /api/ai-usage -----------------------------------------

def _seed_usage(db):
    from models import OptionalSession, TrainingPlan
    from datetime import datetime
    db.add(User(id='u2', email='b@example.com', name='B'))
    at = datetime(2026, 12, 3, 10, 0)
    db.add_all([
        AIUsage(user_id='u1', feature='chat', detail='premium', model='claude-opus-5-5',
                cost_usd=0.5, outcome='ok', created_at=at),
        AIUsage(user_id='u1', feature='plan', detail='new', cost_usd=2.0, outcome='truncated',
                error='ResponseTruncated: hit 48000', created_at=at),
        AIUsage(user_id='u1', feature='optional_session', cost_usd=0.04, outcome='ok', created_at=at),
        AIUsage(user_id='u2', feature='chat', detail='standard', cost_usd=0.1, outcome='ok', created_at=at),
        # another month
        AIUsage(user_id='u1', feature='chat', detail='premium', cost_usd=9.0, outcome='ok',
                created_at=datetime(2026, 11, 30)),
        OptionalSession(user_id='u1', date='2026-12-03', kind='strength', status='done', created_at=at),
        OptionalSession(user_id='u1', date='2026-12-04', kind='mobility', status='suggested', created_at=at),
        TrainingPlan(id='p1', user_id='u1', goal_id='g1', name='P', start_date=at, end_date=at,
                     total_weeks=1, status='active', created_at=at),
    ])
    db.commit()


def test_summary_costs_each_user_and_feature_and_what_it_produced(db):
    from ai_usage_report import summary
    _seed_usage(db)
    s = summary(db, '2026-12')
    assert s['total_usd'] == pytest.approx(2.64) and not s['partial']
    a = next(u for u in s['users'] if u['user_id'] == 'u1')
    assert {f['feature']: f['cost_usd'] for f in a['features']} == {
        'plan': 2.0, 'chat': 0.5, 'optional_session': 0.04}
    assert next(f for f in a['features'] if f['feature'] == 'plan')['wasted_usd'] == 2.0
    assert a['chat_modes'] == [{'mode': 'premium', 'replies': 1, 'cost_usd': 0.5, 'per_reply_usd': 0.5}]
    assert a['produced']['optional_session'] == {'suggested': 2, 'done': 1, 'dismissed': 0, 'cost_usd': 0.04}
    assert a['produced']['plan']['active'] == 1
    assert [f['outcome'] for f in s['failures']] == ['truncated']


def test_summary_can_be_limited_to_one_user(db):
    from ai_usage_report import summary
    _seed_usage(db)
    s = summary(db, '2026-12', {'u2'})
    assert [u['user_id'] for u in s['users']] == ['u2'] and s['total_usd'] == pytest.approx(0.1)
    assert s['failures'] == []


def test_summary_totals_cost_by_model_family(db):
    from ai_usage_report import summary
    from datetime import datetime
    at = datetime(2026, 12, 5, 9, 0)
    db.add_all([
        AIUsage(user_id='u1', feature='chat', provider='anthropic', model='claude-sonnet-5-5',
                cost_usd=0.4, outcome='ok', created_at=at),
        AIUsage(user_id='u1', feature='chat', provider='anthropic', model='claude-sonnet-5-5',
                cost_usd=0.25, outcome='ok', created_at=at),
        AIUsage(user_id='u1', feature='chat', provider='anthropic', model='claude-opus-5-5',
                cost_usd=0.1, outcome='ok', created_at=at),
        # a refusal fallback answered on Opus 4.8: same family
        AIUsage(user_id='u1', feature='chat', provider='anthropic', model='claude-opus-4-8',
                cost_usd=0.05, outcome='ok', created_at=at),
        AIUsage(user_id='u1', feature='workout_feedback', provider='anthropic',
                model='claude-haiku-4-5-20251001', cost_usd=0.002, outcome='ok', created_at=at),
        AIUsage(user_id='u1', feature='chat', provider='gemini', model='gemini-3.5-flash-lite',
                cost_usd=0.0, outcome='ok', created_at=at),
        AIUsage(user_id='u1', feature='food', provider='gemini', model='gemini-3.5-flash-lite',
                cost_usd=0.0, outcome='ok', created_at=at),
    ])
    db.commit()
    s = summary(db, '2026-12')
    assert s['models'] == [
        {'model': 'Sonnet', 'calls': 2, 'cost_usd': 0.65, 'free': False},
        {'model': 'Opus', 'calls': 2, 'cost_usd': 0.15, 'free': False},
        {'model': 'Haiku', 'calls': 1, 'cost_usd': 0.002, 'free': False},
        {'model': 'Gemini', 'calls': 2, 'cost_usd': 0.0, 'free': True},
    ]
    assert summary(db, '2026-11')['models'] == []


def test_months_before_logging_are_marked_partial(db):
    from ai_usage_report import summary
    assert summary(db, '2026-11')['partial'] is True


@pytest.fixture
def client(db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'SessionLocal', database.SessionLocal)
    signed_in = {}
    monkeypatch.setattr(app_module, 'get_current_user', lambda: signed_in.get('user'))
    app_module.app.config['TESTING'] = True
    with app_module.app.test_client() as c:
        c.sign_in = lambda uid: signed_in.update(user=db.get(User, uid))
        yield c


def test_api_shows_an_admin_every_user(db, client):
    _seed_usage(db)
    db.get(User, 'u1').is_admin = True
    db.commit()
    client.sign_in('u1')
    data = client.get('/api/ai-usage?month=2026-12').get_json()
    assert data['scope'] == 'all'
    assert {u['user_id'] for u in data['users']} == {'u1', 'u2'}


def test_api_shows_anyone_else_only_themselves(db, client):
    _seed_usage(db)
    client.sign_in('u2')
    data = client.get('/api/ai-usage?month=2026-12').get_json()
    assert data['scope'] == 'self'
    assert [u['user_id'] for u in data['users']] == ['u2']
    assert data['failures'] == []  # u1's failure isn't shown to u2


def test_api_rejects_a_bad_month_and_needs_a_login(db, client):
    client.sign_in('u1')
    assert client.get('/api/ai-usage?month=2026-13').status_code == 400
    client.sign_in('nobody')
    assert client.get('/api/ai-usage').status_code == 401
