"""The server's secret keys: made once, kept, never replaced (server_keys.py),
and what else a start with no settings relies on"""
import os
import stat
import subprocess
import sys

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
import server_keys
from models import Base, User, UserSettings


@pytest.fixture
def engine(monkeypatch, tmp_path):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.delenv('ENCRYPTION_KEY', raising=False)
    monkeypatch.delenv('FLASK_SECRET_KEY', raising=False)
    engine = create_engine(f'sqlite:///{tmp_path}/app.db')
    monkeypatch.setattr(database, 'engine', engine)
    return engine


def _store_password(engine, encrypted):
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        db.add(User(id='u', email='a@example.com'))
        db.add(UserSettings(user_id='u', garmin_email='a@example.com', garmin_data_dir='x',
                            garmin_password_encrypted=encrypted))
        db.commit()


@pytest.mark.parametrize('make', [server_keys.encryption_key, server_keys.flask_secret_key])
def test_a_key_is_made_once_and_kept(engine, tmp_path, make):
    key = make()
    assert key and make() == key
    files = list((tmp_path / 'keys').iterdir())
    assert [f.read_text() for f in files] == [key]
    assert stat.S_IMODE(files[0].stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / 'keys').stat().st_mode) == 0o700


def test_the_encryption_key_works(engine):
    Fernet(server_keys.encryption_key().encode())


def test_the_environment_wins_and_nothing_is_saved(engine, monkeypatch, tmp_path):
    monkeypatch.setenv('ENCRYPTION_KEY', 'from-env')
    monkeypatch.setenv('FLASK_SECRET_KEY', 'also-from-env')
    assert server_keys.encryption_key() == 'from-env'
    assert server_keys.flask_secret_key() == 'also-from-env'
    assert not (tmp_path / 'keys').exists()


def test_a_key_another_process_saved_first_is_used(engine):
    assert server_keys._save('FLASK_SECRET_KEY', 'first') == 'first'
    assert server_keys._save('FLASK_SECRET_KEY', 'second') == 'first'


def test_an_empty_key_file_says_what_to_do(engine, tmp_path):
    (tmp_path / 'keys').mkdir()
    (tmp_path / 'keys' / 'flask_secret_key').touch()
    with pytest.raises(RuntimeError, match='is empty'):
        server_keys.flask_secret_key()


def test_a_lost_encryption_key_is_never_replaced(engine, tmp_path):
    _store_password(engine, 'encrypted under the lost key')
    with pytest.raises(RuntimeError, match='ENCRYPTION_KEY is missing'):
        server_keys.encryption_key()
    assert not (tmp_path / 'keys').exists()


def test_a_saved_key_is_used_with_passwords_stored(engine):
    key = server_keys.encryption_key()
    _store_password(engine, 'encrypted under it')
    assert server_keys.encryption_key() == key


def test_an_account_with_no_garmin_password_doesnt_block_a_new_key(engine):
    _store_password(engine, None)
    assert server_keys.encryption_key()


def test_the_app_starts_with_no_keys_and_reuses_them(tmp_path):
    # Blank rather than unset: load_dotenv would fill an unset one from a real .env
    env = {**os.environ, 'FLASK_SECRET_KEY': '', 'ENCRYPTION_KEY': '', 'DATA_DIR': str(tmp_path),
           'DATABASE_URL': f'sqlite:///{tmp_path}/app.db'}

    def start():
        run = subprocess.run([sys.executable, '-c', 'import app; print("KEY", app.app.config["SECRET_KEY"])'],
                             env=env, capture_output=True, text=True,
                             cwd=os.path.dirname(os.path.abspath(__file__)))
        assert run.returncode == 0, run.stderr
        return run.stdout.split('KEY ')[1].strip()

    key = start()
    assert key == (tmp_path / 'keys' / 'flask_secret_key').read_text()
    assert start() == key


@pytest.mark.parametrize('value', [None, ''])
def test_claude_is_the_default_provider(monkeypatch, value):
    import llm_client
    from anthropic_client import AnthropicClient
    monkeypatch.setenv('CLAUDE_API_KEY', 'x')
    if value is None:
        monkeypatch.delenv('LLM_PROVIDER', raising=False)
    else:
        monkeypatch.setenv('LLM_PROVIDER', value)
    assert isinstance(llm_client.get_llm_client(), AnthropicClient)


def test_every_response_carries_the_protection_headers(monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'ensure_db', lambda: None)
    client = app_module.app.test_client()
    for path in ('/api/health', '/api/no-such-route', '/'):
        headers = client.get(path).headers
        assert headers['X-Frame-Options'] == 'DENY'
        assert headers['X-Content-Type-Options'] == 'nosniff'
        assert headers['Referrer-Policy'] == 'strict-origin-when-cross-origin'
        assert headers['Content-Security-Policy'] == "frame-ancestors 'none'"
