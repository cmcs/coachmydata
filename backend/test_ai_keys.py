"""AI keys entered in the app: admins only, kept encrypted, never sent back, and
the environment's key wins (ai_keys.py and /api/admin/ai-keys)"""
import anthropic
import httpx
import pytest
from google.genai import errors as genai_errors
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import ai_keys
import database
import llm_client
from models import AIKey, Base, User, UserSettings

pytestmark = pytest.mark.saved_ai_keys
KEY = 'sk-ant-secret'


@pytest.fixture
def db(monkeypatch, tmp_path):
    for var in ('CLAUDE_API_KEY', 'ANTHROPIC_API_KEY', 'GEMINI_API_KEY', 'LLM_PROVIDER'):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    engine = create_engine(f'sqlite:///{tmp_path}/test.db')
    Base.metadata.create_all(engine)
    monkeypatch.setattr(database, 'SessionLocal', sessionmaker(bind=engine))
    with database.SessionLocal() as s:
        s.add_all([User(id='admin', email='a@example.com', is_admin=True), User(id='u2', email='b@example.com')])
        s.commit()
        yield s


@pytest.fixture
def client(db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'SessionLocal', database.SessionLocal)
    monkeypatch.setattr(app_module, 'ensure_db', lambda: None)
    who = {'id': 'admin'}
    monkeypatch.setattr(app_module, 'get_current_user', lambda: who['id'] and db.get(User, who['id']))
    monkeypatch.setattr(ai_keys, '_list_a_model', lambda name, key: None)  # no network
    c = app_module.app.test_client()
    c.sign_in = lambda uid: who.update(id=uid)
    return c


def _save(client, name='claude', key=KEY):
    return client.put(f'/api/admin/ai-keys/{name}', json={'key': key})


def test_a_saved_key_is_encrypted_and_used_without_a_restart(client, db):
    assert ai_keys.get('claude') is None
    assert _save(client, key=f'  {KEY}\n').status_code == 200
    assert KEY not in db.query(AIKey).one().key_encrypted
    assert llm_client.get_llm_client().client.api_key == KEY


def test_the_key_never_comes_back(client):
    saved = _save(client)
    listed = client.get('/api/admin/ai-keys')
    assert listed.get_json() == saved.get_json() == {'keys': {'claude': 'app', 'gemini': None}, 'needed': 'claude'}


def test_a_gemini_key_turns_on_the_free_client(client):
    assert llm_client.get_free_chat_client() is None
    _save(client, 'gemini', 'g-key')
    assert llm_client.get_free_chat_client() is not None


def test_a_new_key_replaces_the_old_and_can_be_removed(client):
    _save(client)
    _save(client, key='sk-new')
    assert ai_keys.get('claude') == 'sk-new'
    assert client.delete('/api/admin/ai-keys/claude').get_json()['keys']['claude'] is None
    assert ai_keys.get('claude') is None


@pytest.mark.parametrize('var', ['CLAUDE_API_KEY', 'ANTHROPIC_API_KEY'])
def test_the_environment_wins(client, monkeypatch, var):
    _save(client)
    monkeypatch.setenv(var, 'from-env')
    assert ai_keys.get('claude') == 'from-env'
    assert client.get('/api/admin/ai-keys').get_json()['keys']['claude'] == 'env'
    assert _save(client, key='other').status_code == 409


def test_admins_only(client):
    for user, status in (('u2', 403), (None, 401)):
        client.sign_in(user)
        assert client.get('/api/admin/ai-keys').status_code == status
        assert _save(client).status_code == status
        assert client.delete('/api/admin/ai-keys/claude').status_code == status


@pytest.mark.parametrize('name, key, status', [
    ('claude', '', 400), ('claude', None, 400), ('claude', 'two words', 400), ('claude', 'clé', 400),
    ('claude', 'a\nb', 400), ('openai', 'x', 404)])
def test_bad_keys_are_refused(client, db, name, key, status):
    assert _save(client, name, key).status_code == status
    assert db.query(AIKey).count() == 0


def _claude_error(status):
    response = httpx.Response(status, request=httpx.Request('GET', 'https://api.anthropic.com/v1/models'),
                              json={'type': 'error', 'error': {'type': 'x', 'message': 'no'}})
    return anthropic.Anthropic(api_key='x')._make_status_error_from_response(response)


@pytest.mark.parametrize('name, error, saved', [
    ('claude', _claude_error(401), False),
    ('gemini', genai_errors.ClientError(400, {'error': {'message': 'API key not valid.'}}), False),
    # These don't say the key is wrong
    ('claude', _claude_error(529), True),
    ('claude', httpx.ConnectError('offline'), True),
    ('gemini', genai_errors.ClientError(429, {'error': {'message': 'quota'}}), True)])
def test_only_a_key_the_provider_refuses_isnt_saved(client, db, monkeypatch, name, error, saved):
    def fail(*args):
        raise error
    monkeypatch.setattr(ai_keys, '_list_a_model', fail)
    r = _save(client, name)
    assert r.status_code == (200 if saved else 400)
    assert saved or "didn't accept this key" in r.get_json()['error']
    assert db.query(AIKey).count() == saved


def test_a_refused_key_leaves_the_old_one(client, monkeypatch):
    _save(client)
    monkeypatch.setattr(ai_keys, '_refused', lambda name, key: True)
    assert _save(client, key='sk-wrong').status_code == 400
    assert ai_keys.get('claude') == KEY


def test_a_key_saved_under_another_encryption_key_counts_as_missing(client, db):
    db.add(AIKey(name='claude', key_encrypted='not readable'))
    db.commit()
    assert ai_keys.get('claude') is None and ai_keys.missing()


def _asks(client):
    return client.get('/api/setup/status').get_json()['needs_ai_key']


def test_setup_asks_an_admin_with_no_key_once(client, db, monkeypatch):
    assert _asks(client) is True
    client.sign_in('u2')
    assert _asks(client) is False
    client.sign_in('admin')
    monkeypatch.setenv('LLM_PROVIDER', 'bedrock')
    assert _asks(client) is False
    monkeypatch.setenv('LLM_PROVIDER', 'gemini')
    assert _asks(client) is True
    monkeypatch.delenv('LLM_PROVIDER')
    # Skipped, then Garmin connected: not asked again
    db.add(UserSettings(user_id='admin', garmin_email='a', garmin_data_dir='x', garmin_password_encrypted='x'))
    db.commit()
    assert _asks(client) is False


def test_setup_doesnt_ask_with_a_key(client):
    _save(client)
    assert _asks(client) is False
