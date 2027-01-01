"""
Tests for sync_start.start_sync, shared by the Sync button and Home
Assistant's hook (/api/hooks/sync).

HA fires on wake and on each new activity, sometimes close together, and each
sync starts its own Chromium in a 2 GB container. So a second request while a
sync is running is skipped. A job stuck in 'running' (one from 2 Sep 2026
never finished) mustn't block syncing for good, so only recent ones count.
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import sync_start
from models import SyncJob


class _FakeUser:
    def __init__(self, id):
        self.id = id


@pytest.fixture
def db_session():
    from database import Base
    import models  # noqa: F401 — registers model classes on Base.metadata

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture
def started(monkeypatch):
    """Record sync_async calls instead of running garmin-givemydata."""
    calls = []

    class _FakeGarminSync:
        def __init__(self, user, settings, db):
            pass

        def sync_async(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(sync_start, 'GarminSync', _FakeGarminSync)
    return calls


def _job(db, status, started_ago, completed_ago=None):
    now = datetime.utcnow()
    db.add(SyncJob(user_id='u1', status=status, started_at=now - started_ago,
                   completed_at=now - completed_ago if completed_ago is not None else None))
    db.commit()


def test_starts_a_sync_with_no_history(db_session, started):
    result = sync_start.start_sync(db_session, _FakeUser('u1'), settings=None)

    assert result['success'] is True
    assert started == [{'days': None, 'full': False, 'sync_job_id': result['sync_job_id'], 'automatic': False}]
    job = db_session.query(SyncJob).one()
    assert job.status == 'pending' and job.user_id == 'u1'


def test_skips_while_a_sync_is_running(db_session, started):
    _job(db_session, 'running', timedelta(seconds=20))

    result = sync_start.start_sync(db_session, _FakeUser('u1'), settings=None, force=True)

    assert result['skipped'] is True
    assert started == []


def test_a_stuck_running_job_does_not_block(db_session, started):
    _job(db_session, 'running', timedelta(days=50))

    result = sync_start.start_sync(db_session, _FakeUser('u1'), settings=None)

    assert result['success'] is True
    assert len(started) == 1


def test_a_long_sync_still_running_here_blocks_a_second_one(db_session, started, monkeypatch):
    _job(db_session, 'running', timedelta(minutes=25))
    monkeypatch.setattr(sync_start, 'ACTIVE_JOBS', {db_session.query(SyncJob).one().id})

    assert sync_start.start_sync(db_session, _FakeUser('u1'), settings=None)['skipped'] is True
    assert started == []


@pytest.mark.parametrize('fails', [False, True])
def test_a_job_is_active_while_its_thread_runs(monkeypatch, fails):
    import threading
    import garmin_sync
    seen, go = [], threading.Event()

    def fake_sync(self, days, full, job_id, first, automatic):
        seen.append((job_id in garmin_sync.ACTIVE_JOBS, first))
        go.wait(5)
        if fails:
            raise SystemExit  # quiet in a thread

    monkeypatch.setattr(garmin_sync.GarminSync, 'sync', fake_sync)
    sync = object.__new__(garmin_sync.GarminSync)
    thread = sync.sync_async(sync_job_id='j1', first=True)
    assert 'j1' in garmin_sync.ACTIVE_JOBS
    go.set()
    thread.join(5)
    assert seen == [(True, True)] and 'j1' not in garmin_sync.ACTIVE_JOBS


def test_first_and_full_syncs_get_longer():
    from garmin_sync import max_runtime
    assert (max_runtime(), max_runtime(full=True), max_runtime(first=True)) == (300, 1800, 1800)


def test_another_users_running_sync_does_not_block(db_session, started):
    db_session.add(SyncJob(user_id='u2', status='running', started_at=datetime.utcnow()))
    db_session.commit()

    result = sync_start.start_sync(db_session, _FakeUser('u1'), settings=None)

    assert result['success'] is True


def test_cooldown_after_a_recent_success(db_session, started):
    _job(db_session, 'success', timedelta(seconds=50), completed_ago=timedelta(seconds=10))

    assert sync_start.start_sync(db_session, _FakeUser('u1'), settings=None)['skipped'] is True
    assert sync_start.start_sync(db_session, _FakeUser('u1'), settings=None, force=True)['success'] is True


def test_the_demo_has_nothing_to_sync(db_session, started, monkeypatch):
    monkeypatch.setenv('DEMO', '1')
    result = sync_start.start_sync(db_session, _FakeUser('u1'), None)
    assert result == {'skipped': True, 'demo': True, 'message': sync_start.DEMO_MESSAGE}
    assert started == [] and db_session.query(SyncJob).count() == 0
