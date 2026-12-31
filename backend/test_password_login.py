"""One password for a server without Google sign-in (password_login.py), its
endpoints, and which logins stay valid"""
import stat

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
import password_login
import paths
from models import Base, User

SETUP = {'email': ' Me@Example.com ', 'password': 'correct horse'}


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    engine = create_engine(f'sqlite:///{tmp_path}/test.db')
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', s)
    with s() as db:
        yield db


@pytest.fixture
def module(db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'SessionLocal', database.SessionLocal)
    monkeypatch.setattr(app_module, 'ensure_db', lambda: None)
    monkeypatch.setattr(app_module, 'GOOGLE_ENABLED', False)
    monkeypatch.setattr(app_module, 'DEV_LOGIN_ENABLED', False)
    monkeypatch.setitem(app_module.app.config, 'SESSION_COOKIE_SECURE', False)
    return app_module


@pytest.fixture
def client(module):
    return module.app.test_client()


def _config(client):
    return client.get('/api/auth/config').get_json()


def _signed_in(client):
    return client.get('/api/auth/me').status_code == 200


def test_first_visit_sets_the_password_and_makes_the_admin(db, client):
    assert _config(client)['password'] == {'is_set': False, 'needs_email': True}
    assert client.post('/api/auth/password/setup', json=SETUP).status_code == 200
    user = db.query(User).one()
    assert user.email == 'me@example.com' and user.is_admin
    me = client.get('/api/auth/me').get_json()['user']
    assert me['id'] == user.id and me['sign_in'] == 'password'
    assert _config(client)['password'] == {'is_set': True, 'needs_email': False}


def test_only_a_hash_is_kept_and_only_its_owner_can_read_it(db, client):
    client.post('/api/auth/password/setup', json=SETUP)
    f = password_login.password_file()
    assert 'correct horse' not in f.read_text()
    assert stat.S_IMODE(f.stat().st_mode) == 0o600


def test_later_visits_need_the_password(client, module):
    client.post('/api/auth/password/setup', json=SETUP)
    other = module.app.test_client()
    assert not _signed_in(other)
    r = other.post('/api/auth/password', json={'password': 'wrong'})
    assert r.status_code == 401 and r.get_json()['error'] == 'Wrong password'
    assert not _signed_in(other)
    assert other.post('/api/auth/password', json={'password': 'correct horse'}).status_code == 200
    assert _signed_in(other)


def test_a_password_cant_be_set_over_an_existing_one(db, client, module):
    client.post('/api/auth/password/setup', json=SETUP)
    before = password_login.fingerprint()
    other = module.app.test_client()
    r = other.post('/api/auth/password/setup', json={'email': 'x@example.com', 'password': 'mine now'})
    assert r.status_code == 409
    assert password_login.fingerprint() == before and not _signed_in(other)
    assert db.query(User).count() == 1


def test_losing_the_race_to_set_it_leaves_no_account(db, monkeypatch):
    password_login.password_file().write_text('set by someone else')
    monkeypatch.setattr(password_login, 'is_set', lambda: False)
    with pytest.raises(password_login.PasswordError):
        password_login.set_password(db, 'pw', 'me@example.com')
    assert db.query(User).count() == 0


def test_deleting_the_file_resets_and_signs_out_every_device(db, client, module):
    client.post('/api/auth/password/setup', json=SETUP)
    user_id = db.query(User).one().id
    password_login.password_file().unlink()
    assert not _signed_in(client)
    assert _config(client)['password'] == {'is_set': False, 'needs_email': False}

    # The next visitor chooses a new one, with no email, and gets the same account
    other = module.app.test_client()
    assert other.post('/api/auth/password/setup', json={'password': 'new one'}).status_code == 200
    assert other.get('/api/auth/me').get_json()['user']['id'] == user_id
    assert db.query(User).count() == 1
    assert not _signed_in(client)  # the old login stays out


@pytest.mark.parametrize('email', [None, '', 'me', 'me@', 'a b@example.com', '../../x@example.com',
                                   'me@../x', 'me\\x@example.com', 'a@b@example.com', 'a' * 250 + '@b.ie', 5])
def test_bad_emails_are_refused(db, client, email):
    r = client.post('/api/auth/password/setup', json={'email': email, 'password': 'pw'})
    assert r.status_code == 400
    assert not password_login.is_set() and db.query(User).count() == 0


@pytest.mark.parametrize('body', [{}, {'password': ''}, {'password': 5}, ['password'], 'password'])
def test_missing_passwords_are_refused(client, body):
    assert client.post('/api/auth/password', json=body).status_code == 400
    assert client.post('/api/auth/password/setup', json=body).status_code == 400
    assert not password_login.is_set()


def test_a_form_post_from_another_site_sets_nothing(client):
    """Only JSON counts: a browser can't send that cross-site without CORS"""
    assert client.post('/api/auth/password/setup', data=SETUP).status_code == 400
    assert not password_login.is_set()


def test_several_accounts_need_google(db, client):
    db.add_all([User(email='a@example.com'), User(email='b@example.com')])
    db.commit()
    assert 'Google' in _config(client)['password']['error']
    assert client.post('/api/auth/password/setup', json=SETUP).status_code == 409
    assert not password_login.is_set()


def test_password_left_behind_without_an_account(db, client):
    client.post('/api/auth/password/setup', json=SETUP)
    db.query(User).delete()
    db.commit()
    r = client.post('/api/auth/password', json={'password': 'correct horse'})
    assert r.status_code == 409 and 'delete the password file' in r.get_json()['error']


def test_with_google_set_up_the_password_is_ignored(db, client, module, monkeypatch):
    client.post('/api/auth/password/setup', json=SETUP)
    monkeypatch.setattr(module, 'GOOGLE_ENABLED', True)
    assert _config(client)['google'] is True and _config(client)['password'] is None
    assert not _signed_in(client)
    assert client.post('/api/auth/password', json={'password': 'correct horse'}).status_code == 404
    assert client.post('/api/auth/password/setup', json=SETUP).status_code == 404

    # The same email through Google is the same account
    monkeypatch.setattr(module.oauth.google, 'authorize_access_token',
                        lambda: {'userinfo': {'email': 'me@example.com', 'name': 'Me'}})
    assert client.get('/api/auth/callback/google').headers['Location'] == '/'
    me = client.get('/api/auth/me').get_json()['user']
    assert me['id'] == db.query(User).one().id and me['sign_in'] == 'google'


def test_a_google_login_doesnt_count_as_the_password(db, client, module, monkeypatch):
    db.add(User(id='u1', email='me@example.com'))
    db.commit()
    with client.session_transaction() as s:
        s['user_id'] = 'u1'
    assert not _signed_in(client)
    monkeypatch.setattr(module, 'GOOGLE_ENABLED', True)
    assert _signed_in(client)


def test_dev_login_keeps_its_own_sign_in(client, module, monkeypatch):
    monkeypatch.setattr(module, 'DEV_LOGIN_ENABLED', True)
    assert _config(client)['password'] is None
    assert client.post('/api/auth/password/setup', json=SETUP).status_code == 404


@pytest.mark.parametrize('settings, secure', [
    ({}, True), ({'CADDYFILE': 'Caddyfile'}, True), ({'CADDYFILE': 'Caddyfile.route53'}, True),
    ({'CADDYFILE': 'Caddyfile.http'}, False), ({'PLAIN_HTTP': '1'}, False), ({'PLAIN_HTTP': '0'}, True)])
def test_cookies_need_https_unless_plain_http_is_chosen(settings, secure, tmp_path):
    """In a fresh process, since app.py reads it at import"""
    import os
    import subprocess
    import sys
    env = {**os.environ, 'DATA_DIR': str(tmp_path), 'DATABASE_URL': f'sqlite:///{tmp_path}/app.db',
           'FLASK_ENV': '', 'CADDYFILE': '', 'PLAIN_HTTP': '', **settings}
    out = subprocess.run([sys.executable, '-c',
                          "import app; print(app.app.config['SESSION_COOKIE_SECURE'])"],
                         env=env, capture_output=True, text=True, cwd=paths.PROJECT_ROOT / 'backend')
    assert out.stdout.split()[-1] == str(secure), out.stderr
