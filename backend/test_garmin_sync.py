"""
Tests for GarminSync's process-group cleanup after a sync subprocess exits.

garmin_givemydata.py drives a real Chromium browser via Selenium to log into
Garmin Connect. In production, a plain process.kill() on a timed-out sync left
17 orphaned Chromium processes running for over an hour; a separate sync that
completed *successfully* left 6 more — the browser wasn't reliably closed on
either exit path. _reap_process_group() sweeps the whole process group
(process started with start_new_session=True) instead of just the direct
child, so nothing can outlive the sync regardless of how it finished.
"""
import subprocess
import time

import pytest

from garmin_sync import GarminSync


class _FakeUser:
    def __init__(self, email):
        self.email = email


def _make_sync(tmp_path, monkeypatch):
    # GarminSync.__init__ now derives its data dir from DATA_DIR + user.email
    # (paths.garmin_dir_for) rather than reading it off user_settings — point
    # DATA_DIR at tmp_path so it resolves under the test's own sandbox.
    # No I/O happens at construction time, so a duck-typed settings stand-in
    # is enough here.
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    return GarminSync(user=_FakeUser('test@example.com'), user_settings=object(), db_session=None)


def _is_alive(pid):
    """True if pid exists and isn't a zombie.

    os.kill(pid, 0) succeeds for zombies too — the pid stays in the process
    table, "alive" by that check, until its parent reaps it. That's exactly
    what production showed after killing the leaked Chromium processes: they
    stuck around as <defunct> rather than disappearing. A killed process is
    the outcome we want, so treat Z state as dead here.
    """
    result = subprocess.run(
        ['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True
    )
    stat = result.stdout.strip()
    return bool(stat) and not stat.startswith('Z')


class TestReapProcessGroup:
    def test_kills_direct_process(self, tmp_path, monkeypatch):
        sync = _make_sync(tmp_path, monkeypatch)
        proc = subprocess.Popen(['sleep', '30'], start_new_session=True)
        assert _is_alive(proc.pid)

        sync._reap_process_group(proc)
        time.sleep(0.2)

        assert not _is_alive(proc.pid)
        proc.wait(timeout=2)

    def test_kills_grandchild_processes(self, tmp_path, monkeypatch):
        """Regression: a plain process.kill() only stops the direct child.
        garmin_givemydata.py spawns Chromium as a grandchild — this proves
        the whole process group, not just the leader, gets reaped."""
        sync = _make_sync(tmp_path, monkeypatch)
        pidfile = tmp_path / 'child_pid'
        # Shell forks a background 'sleep' (the grandchild), then waits on it.
        proc = subprocess.Popen(
            ['sh', '-c', f'sleep 30 & echo $! > {pidfile}; wait'],
            start_new_session=True,
        )
        for _ in range(50):  # wait for the shell to fork its child and write the pidfile
            if pidfile.exists():
                break
            time.sleep(0.05)
        child_pid = int(pidfile.read_text().strip())

        assert _is_alive(proc.pid)
        assert _is_alive(child_pid)

        sync._reap_process_group(proc)
        time.sleep(0.2)

        assert not _is_alive(proc.pid)
        assert not _is_alive(child_pid), "grandchild process leaked — this is the production bug"
        proc.wait(timeout=2)

    def test_none_process_is_a_no_op(self, tmp_path, monkeypatch):
        _make_sync(tmp_path, monkeypatch)._reap_process_group(None)  # must not raise

    def test_already_dead_group_is_a_no_op(self, tmp_path, monkeypatch):
        sync = _make_sync(tmp_path, monkeypatch)
        proc = subprocess.Popen(['true'], start_new_session=True)
        proc.wait()
        time.sleep(0.1)
        sync._reap_process_group(proc)  # group already empty — must not raise


if __name__ == '__main__':
    pytest.main([__file__, '-v'])


def test_the_garmin_login_goes_to_the_sync_without_a_file(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import database
    import garmin_sync
    from crypto import encrypt_password
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from models import Base, UserSettings

    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    with Session() as db:
        db.add(UserSettings(user_id='u1', garmin_email='me@example.com', garmin_data_dir='x',
                            garmin_password_encrypted=encrypt_password('s3cret #=')))
        db.commit()
    folder = tmp_path / 'garmin' / 'a@example.com'
    folder.mkdir(parents=True)
    (folder / '.env').write_text('GARMIN_PASSWORD=left by an older version\n')

    seen = {}

    def popen(cmd, env, **kwargs):
        seen.update(env, cmd=cmd, files=[p.name for p in folder.iterdir()])
        raise OSError('stop here')
    monkeypatch.setattr(garmin_sync.subprocess, 'Popen', popen)
    try:
        GarminSync(SimpleNamespace(id='u1', email='a@example.com'), None, None).sync()
    except OSError:
        pass
    assert (seen['GARMIN_EMAIL'], seen['GARMIN_PASSWORD']) == ('me@example.com', 's3cret #=')
    assert seen['files'] == [] and 's3cret' not in ' '.join(seen['cmd'])


@pytest.mark.parametrize('tables, options, days, limit', [
    (None, {}, '90', 1800),
    ('CREATE TABLE daily_summary (d)', {}, '90', 1800),
    ('CREATE TABLE daily_summary (d); INSERT INTO daily_summary VALUES (1)', {}, None, 300),
    (None, {'full': True}, '1095', 1800),
    (None, {'days': 7}, '7', 300),
])
def test_with_nothing_saved_a_sync_goes_as_far_back_as_the_first(tmp_path, monkeypatch, tables, options, days, limit):
    import sqlite3
    from types import SimpleNamespace

    import database
    import garmin_sync
    from crypto import encrypt_password
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from models import Base, UserSettings

    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(database, 'SessionLocal', sessionmaker(bind=engine))
    monkeypatch.setenv('DATA_DIR', str(tmp_path / 'data #1'))  # a path a URI must escape
    with sessionmaker(bind=engine)() as db:
        db.add(UserSettings(user_id='u1', garmin_email='a@example.com', garmin_data_dir='x',
                            garmin_password_encrypted=encrypt_password('pw')))
        db.commit()
    sync = GarminSync(SimpleNamespace(id='u1', email='a@example.com'), None, None)
    if tables:
        sync.data_dir.mkdir(parents=True)
        conn = sqlite3.connect(sync.data_dir / 'garmin.db')
        conn.executescript(tables)
        conn.close()

    seen = {}
    popen = subprocess.Popen

    def start(cmd, **kwargs):
        seen['days'] = cmd[cmd.index('--days') + 1] if '--days' in cmd else None
        return popen(['true'], start_new_session=True, stdout=subprocess.PIPE, text=True)

    def limit_for(full, first):
        seen['limit'] = real_limit(full, first)
        raise OSError('stop here')
    real_limit = garmin_sync.max_runtime
    monkeypatch.setattr(garmin_sync.subprocess, 'Popen', start)
    monkeypatch.setattr(garmin_sync, 'max_runtime', limit_for)
    with pytest.raises(OSError):
        sync.sync(**options)
    assert seen == {'days': days, 'limit': limit}
