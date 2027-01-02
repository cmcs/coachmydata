"""Claude Code's way in (/mcp): who gets in, whose data they get, and that it offers
just what the app's chat does"""
import json
import sqlite3
import time
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import ai_usage
import coach_tools
import database
import mcp_server
import mcp_tokens
import password_login
from coaching_prompt import get_system_message
from models import Base, Goal, MCPToken, User, UserSettings
from paths import garmin_db_for

META = {mcp_server.VERSION_KEY: mcp_server.MODERN, mcp_server.CAPABILITIES_KEY: {}}


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    engine = create_engine(f'sqlite:///{tmp_path}/test.db')
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)
    for module in ('database', 'plan_handler', 'nutrition_handler', 'app'):
        monkeypatch.setattr(f'{module}.SessionLocal', s)
    with s() as db:
        for n in ('1', '2'):
            db.add(User(id=f'u{n}', email=f'u{n}@example.com', name=f'Athlete {n}'))
            db.add(UserSettings(user_id=f'u{n}', garmin_email=f'u{n}@example.com', garmin_data_dir='x'))
            db.add(Goal(id=f'g{n}', user_id=f'u{n}', name=f'Race {n}', race_distance='5k',
                        race_date=datetime(2027, 5, int(n)), status='active'))
        db.commit()
        yield db


@pytest.fixture
def module(db, monkeypatch):
    import app
    monkeypatch.setattr(app, 'ensure_db', lambda: None)
    monkeypatch.setattr(app, 'GOOGLE_ENABLED', True)
    monkeypatch.setitem(app.app.config, 'SESSION_COOKIE_SECURE', False)
    return app


@pytest.fixture
def client(module):
    return module.app.test_client()


@pytest.fixture
def token(db):
    return mcp_tokens.create(db, 'u1')


def ask(client, token, method, headers=None, meta=META, **params):
    sent = {'MCP-Protocol-Version': mcp_server.MODERN, 'Mcp-Method': method}
    if token:
        sent['Authorization'] = f'Bearer {token}'
    if 'name' in params:
        sent['Mcp-Name'] = params['name']
    sent = {k: v for k, v in {**sent, **(headers or {})}.items() if v is not None}
    return client.post('/mcp', headers=sent, json={
        'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': {**params, **({'_meta': meta} if meta else {})}})


def call(client, token, name, **arguments):
    return ask(client, token, 'tools/call', name=name, arguments=arguments).get_json()['result']


def events(response):
    assert response.mimetype == 'text/event-stream'
    return [json.loads(part.split('data: ')[1]) for part in response.get_data(as_text=True).split('\n\n')
            if 'data: ' in part]


def sign_in(client, user_id='u1'):
    with client.session_transaction() as s:
        s['user_id'] = user_id


# ── Who gets in ──────────────────────────────────────────────────────────────

def test_no_token_or_a_wrong_one_is_refused(client, token):
    for bad in (None, 'cmd_wrong', token + 'x', 'é'):
        assert ask(client, bad, 'tools/list').status_code == 401
    assert ask(client, None, 'tools/list', {'Authorization': f'Basic {token}'}).status_code == 401


def test_a_login_cookie_does_nothing_here(client):
    sign_in(client)
    assert client.get('/api/settings/claude-code').status_code == 200
    assert ask(client, None, 'tools/list').status_code == 401


def test_a_token_does_nothing_elsewhere(client, token):
    assert client.get('/api/goals', headers={'Authorization': f'Bearer {token}'}).status_code == 401


def test_web_pages_are_refused(client, token):
    for origin in ('https://evil.example', 'http://localhost', 'null'):
        assert ask(client, token, 'tools/list', {'Origin': origin}).status_code == 403


def test_only_post(client, token):
    for method in (client.get, client.delete):
        assert method('/mcp', headers={'Authorization': f'Bearer {token}'}).status_code == 405


def test_each_token_reaches_only_its_own_athlete(client, db, token):
    other = mcp_tokens.create(db, 'u2')
    for t, race in ((token, 'Race 1'), (other, 'Race 2')):
        text = call(client, t, 'list_goals')['content'][0]['text']
        assert [g['name'] for g in json.loads(text)['goals']] == [race]
    # Nor by asking for the other's by id
    answer, = events(ask(client, token, 'tools/call', name='update_goal',
                         arguments={'goal_id': 'g2', 'name': 'Mine now'}))
    assert 'error' in json.loads(answer['result']['content'][0]['text'])
    db.expire_all()
    assert db.get(Goal, 'g2').name == 'Race 2'


# ── The token ────────────────────────────────────────────────────────────────

def test_made_shown_once_replaced_and_removed(client, db):
    sign_in(client)
    assert client.get('/api/settings/claude-code').get_json() == {'has_token': False, 'token': None}
    first = client.post('/api/settings/claude-code').get_json()
    assert first['has_token'] and first['last_used_at'] is None
    assert first['token'] not in str([c for c in db.query(MCPToken).one().__dict__.values()])

    assert ask(client, first['token'], 'tools/list').status_code == 200
    seen = client.get('/api/settings/claude-code').get_json()
    assert seen['token'] is None and seen['last_used_at']

    second = client.post('/api/settings/claude-code').get_json()['token']
    assert ask(client, first['token'], 'tools/list').status_code == 401
    assert ask(client, second, 'tools/list').status_code == 200
    assert client.delete('/api/settings/claude-code').get_json()['has_token'] is False
    assert ask(client, second, 'tools/list').status_code == 401


def test_settings_need_a_login(client):
    for method in (client.get, client.post, client.delete):
        assert method('/api/settings/claude-code').status_code == 401


def test_a_password_reset_cancels_it(client, db, module, monkeypatch):
    google = mcp_tokens.create(db, 'u2')  # from when the server had Google sign-in
    monkeypatch.setattr(module, 'GOOGLE_ENABLED', False)
    monkeypatch.setattr(module, 'DEV_LOGIN_ENABLED', False)
    assert ask(client, google, 'tools/list').status_code == 401  # no password set yet
    password_login.password_file().write_text('one')
    token = mcp_tokens.create(db, 'u1', module._password_fingerprint())
    assert ask(client, token, 'tools/list').status_code == 200
    password_login.password_file().write_text('two')
    assert ask(client, token, 'tools/list').status_code == 401
    password_login.password_file().unlink()
    assert ask(client, token, 'tools/list').status_code == 401


def test_deleting_the_account_removes_it(client, db, token):
    import admin_users
    db.add(User(id='boss', email='boss@example.com', is_admin=True))
    db.commit()
    admin_users.delete_user(db, db.get(User, 'boss'), 'u1')
    assert ask(client, token, 'tools/list').status_code == 401


# ── The same coach as the app's ──────────────────────────────────────────────

def test_offers_every_tool_the_chat_has(client, token):
    coach, *tools = ask(client, token, 'tools/list').get_json()['result']['tools']
    assert coach['name'] == 'coach_instructions'
    assert [(t['name'], t['description'], t['inputSchema']) for t in tools] == [
        (s['name'], s['description'], s['inputSchema']['json'])
        for s in (t['toolSpec'] for t in coach_tools.TOOLS)]


def test_nothing_that_makes_a_change_is_called_read_only(client, token):
    changes = (coach_tools.PLAN_CHANGES | coach_tools.NUTRITION_CHANGES | coach_tools.STRENGTH_CHANGES
               | {'star_activity', 'activity_coaching_report'})
    assert mcp_server.READ_ONLY | changes | {'coach_instructions'} == mcp_server.TOOL_NAMES
    assert not mcp_server.READ_ONLY & changes
    tools = ask(client, token, 'tools/list').get_json()['result']['tools']
    assert {t['name'] for t in tools if t['annotations']['readOnlyHint']} == mcp_server.READ_ONLY | {'coach_instructions'}


def test_the_coach_prompt_is_the_chats(client, token):
    assert [p['name'] for p in ask(client, token, 'prompts/list').get_json()['result']['prompts']] == ['coach']
    message, = ask(client, token, 'prompts/get', name='coach').get_json()['result']['messages']
    app_prompt = get_system_message(user_name='Athlete 1', db_path=None, user_id='u1')
    assert message['role'] == 'user' and message['content']['text'].startswith(app_prompt)
    assert call(client, token, 'coach_instructions')['content'] == [message['content']]  # for /coach
    assert 'Race 1' in app_prompt and 'Race 2' not in message['content']['text']


def test_the_notes_on_connecting(client, token):
    found = ask(client, token, 'server/discover').get_json()['result']
    assert mcp_server.MODERN in found['supportedVersions']
    assert 'explicit confirmation' in found['instructions'] and 'Elevation' in found['instructions']
    assert len(found['instructions']) < 4096  # Claude Code cuts it there


def test_a_change_is_saved(client, db, token):
    garmin_db = garmin_db_for('u1@example.com')
    garmin_db.parent.mkdir(parents=True)
    sqlite3.connect(garmin_db).close()
    result = call(client, token, 'log_strength', exercises=[{'name': 'Push up', 'sets': [{'reps': 8}]}])
    from models import StrengthLog
    assert not result['isError'] and db.query(StrengthLog).one().user_id == 'u1', result


def test_a_failing_tool_tells_the_model(client, token, monkeypatch):
    def fail(*a):
        raise ValueError('no such run')
    monkeypatch.setattr(coach_tools.CoachTools, 'run', fail)
    assert call(client, token, 'garmin_records') == {
        'resultType': 'complete', 'content': [{'type': 'text', 'text': 'Error: no such run'}], 'isError': True}


def test_without_garmin_connected(client, db, token):
    db.query(UserSettings).delete()
    db.commit()
    assert 'Connect your Garmin account' in call(client, token, 'garmin_records')['content'][0]['text']


# ── Slow tools ───────────────────────────────────────────────────────────────

def test_a_slow_tool_reports_progress_then_answers(client, token, monkeypatch):
    tags = []

    def slow(self, name, tool_input):
        tags.append(dict(ai_usage._tag.get()))
        time.sleep(0.2)
        return {'success': True}
    monkeypatch.setattr(coach_tools.CoachTools, 'run', slow)
    monkeypatch.setattr(mcp_server, 'PROGRESS_SECONDS', 0.05)
    *progress, answer = events(ask(client, token, 'tools/call', name='generate_training_plan',
                                   arguments={}, meta={**META, 'progressToken': 7}))
    steps = [p['params']['progress'] for p in progress]
    assert steps and steps == sorted(set(steps)) and progress[0]['params']['progressToken'] == 7
    assert answer['id'] == 1 and json.loads(answer['result']['content'][0]['text']) == {'success': True}
    assert tags[0]['user_id'] == 'u1' and tags[0]['feature'] == ai_usage.CLAUDE_CODE


# ── The protocol ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize('headers, code', [
    ({'MCP-Protocol-Version': '2025-11-25'}, -32020),
    ({'MCP-Protocol-Version': None}, -32020),
    ({'Mcp-Method': None}, -32020),
    ({'Mcp-Method': 'tools/call'}, -32020),
])
def test_headers_must_match_the_body(client, token, headers, code):
    r = ask(client, token, 'tools/list', headers)
    assert r.status_code == 400 and r.get_json()['error']['code'] == code


def test_a_tool_named_differently_in_the_header_isnt_run(client, token):
    r = ask(client, token, 'tools/call', {'Mcp-Name': 'list_goals'}, name='log_food', arguments={})
    assert r.status_code == 400 and r.get_json()['error']['code'] == -32020


def test_unknown_versions_methods_tools_and_prompts(client, token):
    r = ask(client, token, 'tools/list', {'MCP-Protocol-Version': '2099-01-01'},
            meta={**META, mcp_server.VERSION_KEY: '2099-01-01'})
    assert r.status_code == 400 and r.get_json()['error']['code'] == -32022
    assert mcp_server.MODERN in r.get_json()['error']['data']['supported']
    r = ask(client, token, 'resources/list')
    assert r.status_code == 404 and r.get_json()['error']['code'] == -32601
    for method in ('tools/call', 'prompts/get'):
        assert ask(client, token, method, name='nope').get_json()['error']['code'] == -32602


def test_older_versions_of_claude_code(client, token):
    old = {'MCP-Protocol-Version': None, 'Mcp-Method': None, 'Mcp-Name': None}
    r = ask(client, token, 'initialize', old, meta=None, protocolVersion='2025-06-18').get_json()['result']
    assert r['protocolVersion'] == '2025-06-18' and r['serverInfo']['name'] == 'coachmydata'
    old['MCP-Protocol-Version'] = '2025-06-18'
    r = client.post('/mcp', headers={'Authorization': f'Bearer {token}'},
                    json={'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    assert r.status_code == 202 and r.data == b''
    assert len(ask(client, token, 'tools/list', old, meta=None).get_json()['result']['tools']) == len(coach_tools.TOOLS) + 1


@pytest.mark.parametrize('body', [b'', b'nope', b'[]', b'"x"', b'{"jsonrpc":"2.0","id":1}',
                                  b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":[1]}',
                                  b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{"_meta":3}}'])
def test_nonsense_is_a_400(client, token, body):
    r = client.post('/mcp', data=body, content_type='application/json', headers={'Authorization': f'Bearer {token}'})
    assert r.status_code == 400 and 'error' in r.get_json()
