"""Stars and weather live in app.db; garmin.db (garmin-givemydata's) is only read"""
import sqlite3
import types
from datetime import date, datetime

import pytest
import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
from database import Base
from models import ActivityWeather, StarredActivity, User

EMAIL = 'a@example.com'


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite:///:memory:',
                           connect_args={'check_same_thread': False},
                           poolclass=__import__('sqlalchemy.pool', fromlist=['StaticPool']).StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    s = Session()
    s.add(User(id='u1', email=EMAIL, name='A'))
    s.commit()
    yield s
    s.close()


def _garmin_db(tmp_path, monkeypatch, starred_col=False):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    from paths import garmin_db_for
    path = garmin_db_for(EMAIL)
    path.parent.mkdir(parents=True)
    conn = sqlite3.connect(str(path))
    conn.execute("""CREATE TABLE activity (
        activity_id INTEGER PRIMARY KEY, activity_name TEXT, activity_type TEXT,
        start_time_local TEXT, distance_meters REAL, duration_seconds REAL,
        average_hr REAL, elevation_gain REAL, start_latitude REAL, start_longitude REAL)""")
    rows = [
        (101, 'Old long run', 'running', '2025-01-05 09:00:00', 20000, 6000, 140, 50, 51.9, -8.4),
        (102, 'Easy run', 'running', '2026-11-01 10:07:46', 8000, 2700, 135, 20, 51.9, -8.4),
        (103, 'Treadmill', 'treadmill_running', '2026-11-20 18:00:00', 5000, 1500, 150, 0, None, None),
    ]
    conn.executemany("INSERT INTO activity VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    if starred_col:
        conn.execute("ALTER TABLE activity ADD COLUMN starred INTEGER DEFAULT 0")
        conn.execute("UPDATE activity SET starred = 1 WHERE activity_id IN (101, 103)")
    conn.commit()
    conn.close()
    return path


def _schema(path):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT sql FROM sqlite_master WHERE name = 'activity'").fetchone()[0]
    finally:
        conn.close()


def _router():
    from garmin_router import GarminRouter
    return GarminRouter(types.SimpleNamespace(id='u1', email=EMAIL), None)


# --- stars -----------------------------------------------------------------

def test_star_and_unstar_write_app_db_and_leave_garmin_db_alone(db, tmp_path, monkeypatch):
    path = _garmin_db(tmp_path, monkeypatch)
    before = _schema(path)
    router = _router()

    assert router.star_activity('101')['starred'] is True
    assert [r.activity_id for r in db.query(StarredActivity)] == [101]
    assert router.star_activity(101)['starred'] is True  # starring twice keeps one row
    assert db.query(StarredActivity).count() == 1

    assert router.unstar_activity(101)['starred'] is False
    assert db.query(StarredActivity).count() == 0
    assert _schema(path) == before


def test_starring_an_unknown_activity_stores_nothing(db, tmp_path, monkeypatch):
    _garmin_db(tmp_path, monkeypatch)
    assert 'error' in _router().star_activity(999)
    assert db.query(StarredActivity).count() == 0


def test_activity_lists_flag_starred_rows(db, tmp_path, monkeypatch):
    _garmin_db(tmp_path, monkeypatch)
    router = _router()
    router.star_activity(101)

    starred = router.get_starred_activities()
    assert [a['id'] for a in starred] == [101]
    assert starred[0]['starred'] is True

    flags = {a['id']: a['starred'] for a in router.get_all_activities()}
    assert flags == {101: True, 102: False, 103: False}
    assert {a['id']: a['starred'] for a in router.search_activities()} == flags
    recent = router.get_recent_activities(limit=2)
    assert [a['id'] for a in recent] == [103, 102]


def test_stars_are_per_user(db, tmp_path, monkeypatch):
    _garmin_db(tmp_path, monkeypatch)
    db.add(StarredActivity(user_id='someone-else', activity_id=102))
    db.commit()
    assert _router().get_starred_activities() == []


def test_old_stars_are_copied_then_the_column_dropped(db, tmp_path, monkeypatch):
    from starred import drop_starred_column, stars_in_garmin_db
    path = _garmin_db(tmp_path, monkeypatch, starred_col=True)

    assert sorted(stars_in_garmin_db(path)) == [101, 103]
    drop_starred_column(path)
    assert 'starred' not in _schema(path)
    assert stars_in_garmin_db(path) is None


def test_no_garmin_db_has_no_stars(tmp_path, monkeypatch):
    from starred import stars_in_garmin_db
    assert stars_in_garmin_db(tmp_path / 'missing' / 'garmin.db') is None


def test_migration_copies_every_users_stars(db, tmp_path, monkeypatch):
    """Run the real migration's upgrade() against an app.db at the previous head"""
    import importlib.util
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    path = _garmin_db(tmp_path, monkeypatch, starred_col=True)

    engine = create_engine(f'sqlite:///{tmp_path / "app.db"}')
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE users (id VARCHAR PRIMARY KEY, email VARCHAR)")
        conn.exec_driver_sql(f"INSERT INTO users VALUES ('u1', '{EMAIL}'), ('u2', 'no-garmin@example.com')")
        spec = importlib.util.spec_from_file_location(
            'mig', 'alembic/versions/f1b6d3a9c204_add_starred_and_weather.py')
        mig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig)
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mig.upgrade()
        got = conn.exec_driver_sql("SELECT user_id, activity_id FROM starred_activities ORDER BY activity_id").fetchall()
    assert got == [('u1', 101), ('u1', 103)]
    assert 'starred' not in _schema(path)


# --- weather ---------------------------------------------------------------

def test_weather_hour_is_nearest_the_midpoint():
    from weather_enrichment import weather_hour
    # 10:07:46 + 45 min = 10:52:46 -> 11:00
    assert weather_hour('2026-11-01 10:07:46', 2700) == datetime(2026, 11, 1, 11)
    # 09:00 + 50 min = 09:50 -> 10:00; a short one stays in its hour
    assert weather_hour('2025-01-05 09:00:00', 6000) == datetime(2025, 1, 5, 10)
    assert weather_hour('2025-01-05 09:00:00', 1200) == datetime(2025, 1, 5, 9)


class _Resp:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def _hourly(day, temp=8.5):
    hours = [f'{day}T{h:02d}:00' for h in range(24)]
    return {'hourly': {
        'time': hours,
        'temperature_2m': [temp] * 24,
        'apparent_temperature': [5.1] * 24,
        'relative_humidity_2m': [91] * 24,
        'wind_speed_10m': [18.4] * 24,
        'wind_direction_10m': [247.6] * 24,
        'precipitation': [0.6] * 24,
        'weather_code': [61] * 24,
    }}


class _Get:
    """Records calls; answers with a day of hourly data"""
    def __init__(self, temp=8.5, fail=False):
        self.calls, self.temp, self.fail = [], temp, fail

    def __call__(self, url, params, timeout):
        self.calls.append((url, params))
        if self.fail:
            raise requests.ConnectionError('offline')
        return _Resp(_hourly(params['start_date'], self.temp))


def test_archive_for_old_runs_and_forecast_for_recent(db, tmp_path, monkeypatch):
    from weather_enrichment import ARCHIVE_URL, FORECAST_URL, enrich_activities
    path = _garmin_db(tmp_path, monkeypatch)
    before = _schema(path)
    get = _Get()

    assert enrich_activities('u1', path, today=date(2026, 11, 4), get=get) == 2
    urls = {p['start_date']: url for url, p in get.calls}
    assert urls == {'2026-11-01': FORECAST_URL, '2025-01-05': ARCHIVE_URL}
    assert all(p['timezone'] == 'auto' for _, p in get.calls)

    w = db.query(ActivityWeather).filter_by(activity_id=102).one()
    assert (w.source, w.observed_at) == ('forecast', datetime(2026, 11, 1, 11))
    assert (w.temperature_c, w.apparent_temperature_c, w.humidity_pct) == (8.5, 5.1, 91)
    assert (w.wind_speed_kmh, w.wind_direction_deg, w.precipitation_mm) == (18.4, 248, 0.6)
    assert (w.weather_code, w.conditions) == (61, 'Slight rain')
    # the treadmill run has no location, so no weather
    assert db.query(ActivityWeather).filter_by(activity_id=103).count() == 0
    assert _schema(path) == before


def test_rows_are_not_refetched_until_the_archive_covers_a_forecast(db, tmp_path, monkeypatch):
    from weather_enrichment import ARCHIVE_URL, enrich_activities
    path = _garmin_db(tmp_path, monkeypatch)
    enrich_activities('u1', path, today=date(2026, 11, 4), get=_Get())

    get = _Get()
    assert enrich_activities('u1', path, today=date(2026, 11, 5), get=get) == 0
    assert get.calls == []

    get = _Get(temp=9.0)
    assert enrich_activities('u1', path, today=date(2026, 11, 7), get=get) == 1
    assert [(url, p['start_date']) for url, p in get.calls] == [(ARCHIVE_URL, '2026-11-01')]
    db.expire_all()
    w = db.query(ActivityWeather).filter_by(activity_id=102).one()
    assert (w.source, w.temperature_c) == ('historical', 9.0)
    assert db.query(ActivityWeather).count() == 2


def test_rows_from_the_era5_archive_are_refetched_from_the_high_res_one(db, tmp_path, monkeypatch):
    from weather_enrichment import ARCHIVE_URL, enrich_activities
    path = _garmin_db(tmp_path, monkeypatch)
    enrich_activities('u1', path, today=date(2026, 11, 4), get=_Get())
    db.query(ActivityWeather).filter_by(activity_id=101).update({'source': 'archive'})
    db.commit()

    get = _Get(temp=20.1)
    assert enrich_activities('u1', path, today=date(2026, 11, 5), get=get) == 1
    assert [(url, p['start_date']) for url, p in get.calls] == [(ARCHIVE_URL, '2025-01-05')]
    db.expire_all()
    w = db.query(ActivityWeather).filter_by(activity_id=101).one()
    assert (w.source, w.temperature_c) == ('historical', 20.1)


def test_missing_hour_stores_nothing(db, tmp_path, monkeypatch):
    from weather_enrichment import enrich_activities
    path = _garmin_db(tmp_path, monkeypatch)
    assert enrich_activities('u1', path, today=date(2026, 11, 4), get=_Get(temp=None)) == 0
    assert db.query(ActivityWeather).count() == 0


def test_a_network_error_stops_the_run(db, tmp_path, monkeypatch):
    from weather_enrichment import enrich_activities
    path = _garmin_db(tmp_path, monkeypatch)
    get = _Get(fail=True)
    assert enrich_activities('u1', path, today=date(2026, 11, 4), get=get) == 0
    assert len(get.calls) == 1


def test_coach_prompt_uses_open_meteo_not_the_wrist(db, tmp_path, monkeypatch):
    from coaching_analysis_prompt import build_coaching_prompt
    from weather_enrichment import enrich_activities, weather_for
    path = _garmin_db(tmp_path, monkeypatch)
    enrich_activities('u1', path, today=date(2026, 11, 4), get=_Get())

    weather = weather_for('u1', 102)
    assert weather['temperature_c'] == 8.5 and weather['hour'] == '11:00'
    summary = {k: None for k in ('name', 'type', 'start_time', 'distance_km', 'duration_minutes',
                                 'moving_duration_minutes', 'avg_pace', 'max_pace', 'average_hr',
                                 'max_hr', 'avg_cadence', 'max_cadence', 'elevation_gain',
                                 'elevation_loss', 'aerobic_training_effect',
                                 'anaerobic_training_effect', 'location_name')}
    summary['date'] = '2026-11-01'
    activity = {'summary': summary, 'splits': [], 'hr_zones': None, 'running_dynamics': None,
                'pace_hr_drift': None, 'trackpoints_sampled': [], 'weather': weather}
    context = {'athlete': None, 'current_goal': None, 'activity_intent': None}
    prompt = build_coaching_prompt(activity, context)
    assert 'Weather (Open-Meteo, 11:00): 8°C, feels like 5°C, humidity 91%, wind 18 km/h' in prompt
    assert 'rain 0.6 mm in the hour, slight rain' in prompt
    assert 'Temperature:' not in prompt
