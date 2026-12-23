"""The first Garmin sync as the page sees it: /api/setup/status decides between
the progress screen and the Dashboard, /api/sync/status drives the progress"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import paths
from models import Base, SyncJob, User, UserSettings


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setenv('DATA_DIR', str(tmp_path / 'data #1'))  # a path a URI must escape
    engine = create_engine(f'sqlite:///{tmp_path}/test.db')
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        s.add(User(id='u1', email='a@example.com'))
        s.add(UserSettings(user_id='u1', garmin_email='a@example.com', garmin_password_encrypted='x',
                           garmin_data_dir='unused'))
        s.commit()
        yield s


@pytest.fixture
def client(db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'SessionLocal', sessionmaker(bind=db.get_bind()))
    monkeypatch.setattr(app_module, 'ensure_db', lambda: None)
    monkeypatch.setattr(app_module, 'get_current_user', lambda: db.get(User, 'u1'))
    return app_module.app.test_client()


def _job(db, status, minutes_ago=1):
    db.add(SyncJob(user_id='u1', status=status, started_at=datetime.utcnow() - timedelta(minutes=minutes_ago)))
    db.commit()


def _garmin_db(*statements):
    path = paths.garmin_db_for('a@example.com')
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        for s in statements:
            conn.execute(s)


TABLES = ('CREATE TABLE activity (activity_id)', 'CREATE TABLE daily_summary (calendar_date)')


def _setup(client):
    s = client.get('/api/setup/status').get_json()
    return s['has_data'], s['first_sync']


@pytest.mark.parametrize('statements', [None, (), TABLES])
def test_progress_shows_until_something_is_saved(db, client, statements):
    _job(db, 'running')
    if statements is not None:
        _garmin_db(*statements)
    assert _setup(client) == (False, True)
    s = client.get('/api/sync/status').get_json()
    assert s['running'] is True and s['has_data'] is False


@pytest.mark.parametrize('row', ["INSERT INTO activity VALUES (1)", "INSERT INTO daily_summary VALUES ('2026-12-23')"])
def test_with_data_the_app_opens_even_mid_sync(db, client, row):
    _job(db, 'running')
    _garmin_db(*TABLES, row)
    assert _setup(client) == (True, False)
    assert client.get('/api/sync/status').get_json()['has_data'] is True


@pytest.mark.parametrize('status, minutes_ago', [('failed', 1), ('running', 20)])
def test_a_failed_or_dead_sync_doesnt_hold_the_progress_screen(db, client, status, minutes_ago):
    _job(db, status, minutes_ago)
    assert _setup(client) == (False, False)
    assert client.get('/api/sync/status').get_json()['running'] is False
