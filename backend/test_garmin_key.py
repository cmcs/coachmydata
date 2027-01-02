"""Syncing with a Garmin key: what's saved, what happens when Garmin or the browser
fails, and keeping the key itself private. Garmin is a stand-in throughout"""
import base64
import json
import sqlite3
import time
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
import garmin_code
import garmin_fit
import garmin_key
import garmin_sync
import sync_start
from crypto import encrypt_password
from models import Base, SyncJob, User, UserSettings

KEY = 'garmin-key-secret'
TODAY = date.today()
RUN = {'activityId': 12345678, 'activityName': 'Easy run!', 'startTimeLocal': f'{TODAY} 07:00:00',
       'activityType': {'typeKey': 'running', 'typeId': 1}, 'distance': 5000.0, 'duration': 1500.0,
       'hrTimeInZone_1': 100.0, 'hrTimeInZone_2': 1400.0}
LAPS = [{'distance': 1000.0, 'duration': 300.0, 'source': 'fit'}] * 3


class _Response:
    def __init__(self, status=200, data=None, text=''):
        self.status_code, self.data, self.text = status, data, text
        self.content = b'x' if data is not None else b''

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f'HTTP {self.status_code}')


def _jwt(n=0):
    body = base64.urlsafe_b64encode(json.dumps({'exp': time.time() + 86400, 'n': n}).encode()).decode().rstrip('=')
    return f'h.{body}.s'


@pytest.fixture
def garmin(monkeypatch):
    """Garmin's API: answers by path, and every path asked for"""
    class Garmin:
        token_status, statuses, asked, tokens = 200, {}, [], 0
        activities = [RUN]

        def post(self, url, headers=None, timeout=None):
            self.tokens += 1
            return _Response(self.token_status, text=_jwt(self.tokens))

        def get(self, session, url, params=None, timeout=None, headers=None):
            path = url.removeprefix(garmin_key.BASE)
            self.asked.append((path, params))
            for part, status in self.statuses.items():
                if part in path:
                    return _Response(status)
            day = (params or {}).get('date') or (params or {}).get('calendarDate')
            if 'search/activities' in path:
                return _Response(data=self.activities if params['start'] == 0 else [])
            if 'download-service' in path:
                return _Response(data='zip')
            if path.startswith('/activity-service'):
                return _Response(data={'activityId': RUN['activityId'], 'summaryDTO': {'directWorkoutRpe': 30}})
            if 'dailySleep' in path:
                return _Response(data={'dailySleepDTO': {'calendarDate': day, 'sleepTimeSeconds': 28000}})
            if 'usersummary/daily' in path:
                return _Response(data={'calendarDate': day, 'totalSteps': 9000, 'restingHeartRate': 48,
                                       'includesWellnessData': True})
            return _Response()

    g = Garmin()
    g.statuses, g.asked = {}, []
    monkeypatch.setattr(garmin_key, '_tokens', {})
    monkeypatch.setattr(garmin_key.requests, 'post', g.post)
    monkeypatch.setattr(garmin_key.requests.Session, 'get', lambda s, *a, **k: g.get(s, *a, **k))
    monkeypatch.setattr(garmin_fit, 'read', lambda archive: (LAPS, []))
    return g


def _rows(folder, sql):
    with sqlite3.connect(folder / 'garmin.db') as conn:
        return conn.execute(sql).fetchall()


def test_a_sync_saves_the_run_its_laps_and_the_days(garmin, tmp_path):
    garmin_key.sync(KEY, tmp_path, days=2)
    assert _rows(tmp_path, 'SELECT activity_type, distance_meters, direct_workout_rpe FROM activity') == [
        ('running', 5000.0, 30)]
    assert _rows(tmp_path, 'SELECT COUNT(*) FROM activity_splits') == [(3,)]
    assert _rows(tmp_path, 'SELECT zone1_seconds, zone2_seconds FROM activity_hr_zones') == [(100.0, 1400.0)]
    days = [((TODAY - timedelta(days=n)).isoformat(),) for n in (2, 1, 0)]
    assert _rows(tmp_path, 'SELECT calendar_date FROM daily_summary ORDER BY 1') == days
    assert _rows(tmp_path, 'SELECT calendar_date FROM sleep ORDER BY 1') == days
    # garmin-givemydata's own file name, so it doesn't download it again
    assert [f.name for f in (tmp_path / 'fit').iterdir()] == [f'{TODAY}_12345678_Easy_run.zip']


def test_the_next_sync_fetches_only_whats_new(garmin, tmp_path):
    garmin_key.sync(KEY, tmp_path, days=5)
    garmin.asked.clear()
    garmin_key.sync(KEY, tmp_path)
    paths = [p for p, _ in garmin.asked]
    assert not any('download-service' in p or p.startswith('/activity-service') for p in paths)
    assert sum('usersummary/daily' in p for p in paths) == 2  # yesterday and today
    assert garmin.tokens == 1  # good for 24 hours


def test_edits_are_picked_up_when_theres_no_browser_to_do_it(garmin, tmp_path):
    garmin_key.sync(KEY, tmp_path, days=2)
    garmin.asked.clear()
    garmin_key.sync(KEY, tmp_path, details_again=True)
    assert any(p == '/activity-service/activity/12345678' for p, _ in garmin.asked)


def test_stopping_half_way_leaves_no_gap(garmin, tmp_path):
    """The next sync starts from the newest day saved"""
    asked = garmin.get

    def limited(session, url, params=None, **kwargs):
        if 'usersummary/daily' in url and params['calendarDate'] == (TODAY - timedelta(days=1)).isoformat():
            return _Response(429)
        return asked(session, url, params=params, **kwargs)

    garmin.get = limited
    with pytest.raises(garmin_key.RateLimited):
        garmin_key.sync(KEY, tmp_path, days=3)
    saved = [r[0] for r in _rows(tmp_path, 'SELECT calendar_date FROM daily_summary ORDER BY 1')]
    assert saved == [(TODAY - timedelta(days=n)).isoformat() for n in (3, 2)]


def test_a_revoked_token_is_replaced_once(garmin, tmp_path):
    garmin.statuses = {'heartRateZones': 401}
    with pytest.raises(garmin_key.KeyRefused):
        garmin_key.sync(KEY, tmp_path, days=1)
    assert garmin.tokens == 2


def test_an_activity_with_no_file_still_syncs(garmin, tmp_path):
    garmin.statuses = {'download-service': 404}
    garmin_key.sync(KEY, tmp_path, days=1)
    assert _rows(tmp_path, 'SELECT COUNT(*) FROM activity') == [(1,)]


def test_the_browsers_laps_replace_the_files(garmin, tmp_path):
    from garmin_mcp.db import get_connection, save_to_db
    garmin_key.sync(KEY, tmp_path, days=1)
    garmin_key.drop_superseded(tmp_path)
    assert _rows(tmp_path, 'SELECT COUNT(*) FROM activity_splits') == [(3,)]  # nothing better yet
    conn = get_connection(str(tmp_path / 'garmin.db'))
    save_to_db(conn, 'activity_splits', {'lapDTOs': [{'distance': 990.0}]}, cal_date='12345678')
    conn.close()
    garmin_key.drop_superseded(tmp_path)
    assert _rows(tmp_path, 'SELECT distance_meters FROM activity_splits') == [(990.0,)]


# ---- laps and sets from the FIT file's own fields

def test_a_lap_in_the_websites_shape():
    lap = garmin_fit._lap(0, {'total_distance': 1000.0, 'total_timer_time': 300.0, 'avg_running_cadence': 86,
                              'avg_fractional_cadence': .5, 'avg_step_length': 949.0,
                              'start_time': datetime(2026, 10, 31, 10, 0)}, 'running')
    assert (lap['distance'], lap['averageRunCadence'], lap['startTimeGMT']) == (1000.0, 173.0, '2026-10-31T10:00:00.0')
    assert lap['strideLength'] == pytest.approx(94.9)


def test_rowing_counts_strokes():
    lap = garmin_fit._lap(0, {'total_cycles': 601, 'avg_cadence': 29, 'avg_fractional_cadence': .9}, 'rowing')
    assert (lap['totalNumberOfStrokes'], lap['averageStrokeCadence']) == (601, 29)


def test_moving_time_needs_a_point_every_second():
    start = datetime(2026, 10, 31, 10, 0)
    lap = {'start_time': start, 'total_timer_time': 100.0, 'total_elapsed_time': 100.0}
    every = [(start + timedelta(seconds=n), 0 if n < 10 else 3.0) for n in range(100)]
    assert garmin_fit._moving(lap, every) == {'movingDuration': 90}
    assert garmin_fit._moving(lap, every[::5]) == {}
    assert garmin_fit._moving(lap | {'sport': 'swimming'}, every) == {}


def test_strength_sets():
    done = garmin_fit._set(0, {'set_type': 'active', 'repetitions': 5, 'weight': 110.0, 'duration': 31.0,
                               'category': (8, 8, None), 'category_subtype': (0, 0, None)})
    assert (done['setType'], done['repetitionCount'], done['weight']) == ('ACTIVE', 5, 110000.0)
    assert done['exercises'][0]['category'] == 'DEADLIFT' and done['exercises'][0]['name'] == 'BARBELL_DEADLIFT'
    rest = garmin_fit._set(1, {'set_type': 'rest', 'duration': 60.0})
    assert rest['setType'] == 'REST' and rest['exercises'] == []
    unknown = garmin_fit._set(2, {'set_type': 'active', 'category': (65534,), 'category_subtype': (None,)})
    assert unknown['exercises'][0] == {'category': 'UNKNOWN', 'name': None, 'probability': 100}


# ---- the key and the browser together

@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setenv('DATA_DIR', str(tmp_path / 'data'))
    engine = create_engine(f'sqlite:///{tmp_path}/test.db')
    Base.metadata.create_all(engine)
    monkeypatch.setattr(database, 'SessionLocal', sessionmaker(bind=engine))
    with database.SessionLocal() as s:
        s.add(User(id='u1', email='a@example.com'))
        s.add(UserSettings(user_id='u1', garmin_email='a@example.com', garmin_data_dir='x',
                           garmin_password_encrypted=encrypt_password('pw'),
                           garmin_key_encrypted=encrypt_password(KEY), browser_synced_at=datetime.utcnow()))
        s.commit()
        yield s


@pytest.fixture
def steps(monkeypatch):
    """What a sync did, in order, with the key's and the browser's part faked"""
    done = []

    class Steps(list):
        key_error = browser_error = None

    done = Steps()

    def key_sync(key, data_dir, days=None, details_again=False, progress=None):
        assert key == KEY
        done.append('key')
        if done.key_error:
            raise done.key_error

    def browser(self, db, job, *args):
        # the page can already show the key's data
        done.append(('browser', bool(job.data_ready)))
        if done.browser_error:
            raise Exception(done.browser_error)

    monkeypatch.setattr(garmin_key, 'sync', key_sync)
    monkeypatch.setattr(garmin_key, 'drop_superseded', lambda folder: done.append('tidy'))
    monkeypatch.setattr(garmin_sync, 'has_daily_data', lambda path: True)
    monkeypatch.setattr(garmin_sync.GarminSync, '_sync_with_browser', browser)
    monkeypatch.setattr(garmin_sync.GarminSync, '_use_new_data',
                        lambda self, db, job, last=True, shoes=False: done.append(('use', last, shoes)))
    return done


def _sync(db, **kwargs):
    job = SyncJob(user_id='u1', status='pending', started_at=datetime.utcnow())
    db.add(job)
    db.commit()
    settings = db.get(UserSettings, 'u1')
    try:
        garmin_sync.GarminSync(db.get(User, 'u1'), settings, db).sync(sync_job_id=job.id, **kwargs)
    except Exception:
        pass
    db.expire_all()
    return job


def _without(db, column):
    setattr(db.get(UserSettings, 'u1'), column, None)
    db.commit()


def test_key_first_then_the_browser(db, steps):
    job = _sync(db)
    assert steps == ['key', ('use', False, False), ('browser', True), 'tidy', ('use', True, True)]
    assert (job.status, job.browser_error) == ('success', None)


def test_password_only_is_as_before(db, steps):
    _without(db, 'garmin_key_encrypted')
    job = _sync(db)
    assert steps == [('browser', False), ('use', True, True)] and job.status == 'success'


def test_key_only_never_opens_a_browser(db, steps):
    _without(db, 'garmin_password_encrypted')
    job = _sync(db)
    assert steps == ['key', ('use', True, False)]
    assert job.status == 'success' and not job.data_ready


def test_a_refused_key_leaves_it_to_the_browser(db, steps):
    steps.key_error = garmin_key.KeyRefused()
    job = _sync(db)
    assert job.status == 'success' and steps == ['key', ('browser', False), 'tidy', ('use', True, True)]
    assert db.get(UserSettings, 'u1').garmin_key_refused is True


def test_a_refused_key_alone_fails_and_says_why(db, steps):
    _without(db, 'garmin_password_encrypted')
    steps.key_error = garmin_key.KeyRefused()
    job = _sync(db)
    assert job.status == 'failed' and "didn't accept your key" in job.error_message


def test_an_unexpected_failure_doesnt_show_its_details(db, steps):
    _without(db, 'garmin_password_encrypted')
    steps.key_error = RuntimeError('https://internal.example/?secret')
    assert 'internal' not in _sync(db).error_message


def test_a_failed_browser_keeps_what_the_key_got(db, steps):
    steps.browser_error = 'Sync failed with code 1\nOutput: /app/secret'
    before = db.get(UserSettings, 'u1').browser_synced_at
    job = _sync(db)
    assert (job.status, job.browser_error) == ('success', garmin_sync.BROWSER_FAILED)
    assert db.get(UserSettings, 'u1').browser_synced_at == before


def test_automatic_syncs_carry_on_with_the_key_while_garmin_wants_a_code(db, steps):
    steps.browser_error = garmin_code.NEEDED
    _sync(db, automatic=True)
    assert sync_start.code_needed(db, 'u1')
    steps.clear()
    job = _sync(db, automatic=True)  # doesn't ask Garmin for another code
    assert steps == ['key', ('use', False, False)] and job.browser_error == garmin_code.NEEDED
    steps.clear()
    steps.browser_error = None
    _sync(db)  # the athlete pressed Sync
    assert ('browser', True) in steps and not sync_start.code_needed(db, 'u1')


@pytest.mark.parametrize('has_key, starts', [(True, True), (False, False)])
def test_only_a_key_lets_an_automatic_sync_start_then(db, monkeypatch, has_key, starts):
    monkeypatch.setattr(garmin_sync.GarminSync, 'sync_async', lambda self, **k: None)
    db.add(SyncJob(user_id='u1', status='failed', error_message=garmin_code.NEEDED, started_at=datetime.utcnow()))
    db.commit()
    if not has_key:
        _without(db, 'garmin_key_encrypted')
    result = sync_start.start_sync(db, db.get(User, 'u1'), db.get(UserSettings, 'u1'), automatic=True)
    assert bool(result.get('success')) is starts


@pytest.mark.parametrize('days_ago, expected', [(0, 7), (3, 7), (20, 21)])
def test_the_browser_goes_back_to_its_own_last_sync(db, days_ago, expected):
    settings = db.get(UserSettings, 'u1')
    settings.browser_synced_at = datetime.combine(TODAY, datetime.min.time()) - timedelta(days=days_ago)
    sync = garmin_sync.GarminSync(db.get(User, 'u1'), settings, db)
    assert sync._browser_since() == TODAY - timedelta(days=expected)


# ---- Settings

@pytest.fixture
def client(db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'SessionLocal', database.SessionLocal)
    monkeypatch.setattr(app_module, 'ensure_db', lambda: None)
    monkeypatch.setattr(app_module, 'get_current_user', lambda: db.get(User, 'u1'))
    _without(db, 'garmin_key_encrypted')
    return app_module.app.test_client()


def _save(client, key=f' {KEY}\n'):
    return client.put('/api/settings/garmin-key', json={'key': key})


def test_a_key_is_checked_encrypted_and_never_sent_back(client, db, garmin):
    saved = _save(client)
    assert saved.get_json() == {'success': True, 'has_key': True} and garmin.tokens == 1
    db.expire_all()
    stored = db.get(UserSettings, 'u1').garmin_key_encrypted
    from crypto import decrypt_password
    assert KEY not in stored and decrypt_password(stored) == KEY
    settings = client.get('/api/settings')
    assert KEY not in settings.get_data(as_text=True) and settings.get_json()['has_key'] is True


@pytest.mark.parametrize('key', ['', None, 'two words', 'kéy'])
def test_what_cant_be_a_key_isnt_sent_to_garmin(client, garmin, key):
    assert _save(client, key).status_code == 400 and garmin.tokens == 0


@pytest.mark.parametrize('garmin_says, status', [(401, 400), (429, 400), (503, 502)])
def test_a_key_that_isnt_confirmed_isnt_saved(client, garmin, garmin_says, status):
    garmin.token_status = garmin_says
    assert _save(client).status_code == status
    assert client.get('/api/settings').get_json()['has_key'] is False


@pytest.mark.parametrize('key_is_for, status', [('runner-1', 200), ('someone-else', 400), (None, 502)])
def test_the_key_must_be_for_the_account_already_synced(client, garmin, monkeypatch, key_is_for, status):
    from paths import garmin_db_for
    path = garmin_db_for('a@example.com')
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE user_profile (key, raw_json)')
        conn.execute("INSERT INTO user_profile VALUES ('social_profile', ?)", (json.dumps({'displayName': 'runner-1'}),))
    monkeypatch.setattr(garmin, 'get', lambda *a, **k: _Response(data={'displayName': key_is_for}))
    saved = _save(client)
    assert saved.status_code == status
    assert client.get('/api/settings').get_json()['has_key'] is (status == 200)
    if key_is_for == 'someone-else':
        assert 'different Garmin account' in saved.get_json()['error']


def test_removing_the_key(client, garmin):
    _save(client)
    assert client.delete('/api/settings/garmin-key').get_json()['has_key'] is False
    assert client.get('/api/settings').get_json()['has_key'] is False
