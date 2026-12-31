"""Garmin's two-step codes: a sync that waits for one, against a stand-in for
garmin-givemydata that prints and reads what the real one does"""
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
import garmin_code
import garmin_sync
import sync_start
from crypto import encrypt_password
from errors import UserError
from models import Base, SyncJob, User, UserSettings

FAKE_TOOL = '''
import os, sys
print("Credentials submitted, waiting for Garmin...")
if os.environ.get("GARMIN_MFA_STDIN") != "1":
    print("  MFA required, but there is no terminal or browser window to enter the code in.")
    print("Login failed!")
    sys.exit(1)
print("  MFA required!")
print("  Enter code here OR in the browser window:")
while (code := input("  Enter MFA code: ")) != "123456":
    print("  MFA code rejected, try again:")
print("Login successful!")
'''


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setenv('DATA_DIR', str(tmp_path / 'data'))
    engine = create_engine(f'sqlite:///{tmp_path}/test.db')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    with Session() as s:
        s.add(User(id='u1', email='a@example.com'))
        s.add(User(id='u2', email='b@example.com'))
        s.add(UserSettings(user_id='u1', garmin_email='a@example.com', garmin_data_dir='x',
                           garmin_password_encrypted=encrypt_password('pw')))
        s.commit()
        yield s


@pytest.fixture
def client(db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'SessionLocal', sessionmaker(bind=db.get_bind()))
    monkeypatch.setattr(app_module, 'ensure_db', lambda: None)
    who = SimpleNamespace(id='u1')
    monkeypatch.setattr(app_module, 'get_current_user', lambda: db.get(User, who.id))
    client = app_module.app.test_client()
    client.who = who
    return client


@pytest.fixture
def tool(monkeypatch):
    """The stand-in tool, with the sync's own one-second pauses shortened"""
    popen = subprocess.Popen

    def start(cmd, cwd=None, **kwargs):
        return popen([sys.executable, '-u', '-c', FAKE_TOOL], **kwargs)
    monkeypatch.setattr(garmin_sync.subprocess, 'Popen', start)
    monkeypatch.setattr(garmin_sync, 'time', SimpleNamespace(time=time.time, sleep=lambda _s: time.sleep(0.01)))
    # Everything after the download is tested elsewhere
    monkeypatch.setattr(garmin_sync.GarminSync, '_enrich_weather_data', lambda self: None)
    monkeypatch.setattr(garmin_sync.GarminSync, '_enrich_elevation_data', lambda self: None)


def _start(db, automatic=False):
    db.add(SyncJob(id='j1', user_id='u1', status='pending', started_at=datetime.utcnow()))
    db.commit()
    user = SimpleNamespace(id='u1', email='a@example.com')
    errors = []

    def run():
        try:
            garmin_sync.GarminSync(user, None, None).sync(sync_job_id='j1', automatic=automatic)
        except Exception as e:
            errors.append(str(e))
    thread = threading.Thread(target=run)
    thread.start()
    return thread, errors


def _until(check, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def _state(client):
    return client.get('/api/sync/status').get_json()['garmin_code']


def _send(client, code):
    return client.post('/api/sync/code', json={'code': code})


def test_a_wrong_code_then_the_right_one(db, client, tool, capfd):
    thread, errors = _start(db)
    assert _until(lambda: _state(client) == 'needed')
    assert _send(client, '000000').status_code == 200
    assert _until(lambda: _state(client) == 'rejected')
    assert _send(client, ' 123 456 ').status_code == 200
    thread.join(10)
    db.expire_all()
    assert errors == [] and db.get(SyncJob, 'j1').status == 'success'
    assert _state(client) is None
    out = capfd.readouterr()
    assert '000000' not in out.err + out.out and '123456' not in out.err + out.out


def test_only_the_athletes_own_sync_takes_their_code(db, client, tool):
    thread, _ = _start(db)
    assert _until(lambda: _state(client) == 'needed')
    client.who.id = 'u2'
    assert _send(client, '123456').status_code == 400
    client.who.id = 'u1'
    assert _state(client) == 'needed'
    _send(client, '123456')
    thread.join(10)


@pytest.mark.parametrize('code', ['', None, '12a456', '123456\n000000x', '١٢٣'])
def test_only_digits_are_sent(code):
    with pytest.raises(UserError, match='digits'):
        garmin_code.submit('j1', code)


def test_a_code_nobody_asked_for_is_refused(db, client):
    r = _send(client, '123456')
    assert r.status_code == 400 and 'Press Sync' in r.get_json()['error']


def test_no_code_in_time_stops_the_sync(db, client, tool, monkeypatch):
    monkeypatch.setattr(garmin_code, 'WAIT', -1)
    thread, errors = _start(db)
    # The real tool prints every 15 seconds while it waits; a wrong code makes the stand-in print
    assert _until(lambda: garmin_code.waiting('j1') is not None or not thread.is_alive())
    if thread.is_alive():
        _send(client, '000000')
    thread.join(10)
    assert errors == [garmin_code.NOT_ENTERED]
    assert client.get('/api/sync/status').get_json()['code_needed'] is True


def test_waiting_doesnt_use_up_the_syncs_time(db, client, tool, monkeypatch):
    monkeypatch.setattr(garmin_sync, 'max_runtime', lambda *a: 1)
    thread, errors = _start(db)
    assert _until(lambda: _state(client) == 'needed')
    time.sleep(1.5)
    _send(client, '123456')
    thread.join(10)
    assert errors == []


def test_an_automatic_sync_stops_and_pauses_the_next_ones(db, client, tool, monkeypatch):
    thread, errors = _start(db, automatic=True)
    thread.join(10)
    assert errors == [garmin_code.NEEDED]
    assert client.get('/api/sync/status').get_json()['code_needed'] is True

    started = []
    monkeypatch.setattr(sync_start.GarminSync, 'sync_async', lambda self, **kw: started.append(kw['automatic']))
    user = db.get(User, 'u1')
    assert sync_start.start_sync(db, user, None, automatic=True)['message'] == garmin_code.NEEDED
    assert started == []
    assert sync_start.start_sync(db, user, None)['success'] is True  # by hand
    assert started == [False]


@pytest.mark.parametrize('status, message', [('success', None), ('failed', 'Sync timed out')])
def test_automatic_syncs_carry_on_after_anything_else(db, status, message):
    now = datetime.utcnow()
    db.add(SyncJob(user_id='u1', status='failed', error_message=garmin_code.NEEDED, started_at=now - timedelta(hours=2)))
    db.add(SyncJob(user_id='u1', status=status, error_message=message, started_at=now - timedelta(hours=1)))
    db.commit()
    assert sync_start.code_needed(db, 'u1') is False


def test_the_hook_starts_an_automatic_sync(db, client, monkeypatch):
    import app as app_module
    seen = {}
    monkeypatch.setenv('SYNC_HOOK_TOKEN', 't')
    monkeypatch.setenv('SYNC_HOOK_EMAIL', 'a@example.com')
    monkeypatch.setattr(app_module, 'start_sync', lambda *a, **kw: seen.update(kw) or {'success': True})
    client.post('/api/hooks/sync', headers={'Authorization': 'Bearer t'}, json={})
    assert seen == {'automatic': True}


def test_the_watch_and_shoes_say_to_press_sync(monkeypatch):
    import garmin_connect_api as api
    monkeypatch.setattr(api.GarminConnectAPI, '__init__', lambda self, **kw: None)
    monkeypatch.setattr(api.GarminConnectAPI, 'close', lambda self: None)
    monkeypatch.setattr(api.GarminConnectAPI, 'login', lambda self: setattr(self, 'mfa_required', True))
    settings = SimpleNamespace(garmin_email='a@example.com', garmin_password_encrypted=encrypt_password('pw'))
    with pytest.raises(UserError, match='Press Sync'):
        with api.garmin_session(settings, 'a@example.com'):
            pass
