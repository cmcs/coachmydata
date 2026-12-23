"""Climb from the terrain under the route (terrain_elevation.py), never the
watch's barometric elevation"""
import sqlite3
import types

import pytest
import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import terrain_elevation as te
from database import Base
from models import ActivityElevation, User

EMAIL = 'a@example.com'
# ~0.00045 deg of latitude is ~50 m
STEP_DEG = 0.00045


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    s = Session()
    s.add(User(id='u1', email=EMAIL, name='A'))
    s.commit()
    yield s
    s.close()


def _track(n, lat=51.9, lon=-8.47, every=STEP_DEG / 5):
    """n points heading north, ~10 m apart by default"""
    return [(lat + i * every, lon) for i in range(n)]


def _garmin_db(tmp_path, monkeypatch, tracks):
    """tracks: {activity_id: [(lat, lon)] or None for no GPS}"""
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    from paths import garmin_db_for
    path = garmin_db_for(EMAIL)
    path.parent.mkdir(parents=True)
    conn = sqlite3.connect(str(path))
    conn.execute("""CREATE TABLE activity (
        activity_id INTEGER PRIMARY KEY, activity_name TEXT, activity_type TEXT,
        start_time_local TEXT, distance_meters REAL, duration_seconds REAL,
        average_hr REAL, elevation_gain REAL, elevation_loss REAL,
        start_latitude REAL, start_longitude REAL)""")
    conn.execute("""CREATE TABLE activity_trackpoints (
        activity_id INTEGER, seq INTEGER, latitude REAL, longitude REAL, altitude_m REAL,
        PRIMARY KEY (activity_id, seq))""")
    for i, (aid, track) in enumerate(tracks.items()):
        start = track[0] if track else (None, None)
        conn.execute("INSERT INTO activity VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (aid, f'Run {aid}', 'running', f'2026-11-{10 + i:02d} 09:00:00', 6000, 1800,
                      140, 458, 250, start[0], start[1]))
        for seq, (lat, lon) in enumerate(track or []):
            conn.execute("INSERT INTO activity_trackpoints VALUES (?,?,?,?,?)",
                         (aid, seq, lat, lon, 400.0 + seq))  # the watch's drifting altitude
    conn.commit()
    conn.close()
    return path


class FakeGet:
    """Open-Meteo's elevation API: height = height_at(lat, lon). `fail_on`
    makes that call (1-based) answer 429"""
    def __init__(self, height_at=lambda lat, lon: 10.0, fail_on=None):
        self.height_at, self.fail_on, self.calls = height_at, fail_on, []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append(params)
        lats = [float(x) for x in params['latitude'].split(',')]
        lons = [float(x) for x in params['longitude'].split(',')]
        status = 429 if self.fail_on == len(self.calls) else 200
        heights = [self.height_at(a, o) for a, o in zip(lats, lons)]

        def raise_for_status():
            if status != 200:
                raise requests.HTTPError(f'{status} Too Many Requests')
        return types.SimpleNamespace(status_code=status, raise_for_status=raise_for_status,
                                     json=lambda: {'elevation': heights})


# --- the sums -------------------------------------------------------------

def test_noise_under_the_step_adds_nothing():
    assert te.climb([10, 12, 10, 11.5, 9, 10.5]) == (0, 0)


def test_a_loop_climbs_what_it_descends():
    gain, loss = te.climb([5, 10, 20, 30, 28, 30, 20, 10, 5])
    assert gain == 25 and loss == 25


def test_a_steady_rise_counts_in_full():
    assert te.climb([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]) == (9, 0)


def test_route_is_sampled_every_50_m_with_both_ends():
    track = _track(101)  # ~10 m apart, ~1 km
    sampled = te.sample_route(track)
    assert sampled[0] == track[0] and sampled[-1] == track[-1]
    assert 20 <= len(sampled) <= 22  # 1 km / 50 m, plus the start


def test_requests_go_100_points_at_a_time():
    get = FakeGet()
    te.fetch_heights(_track(250), get=get)
    assert [len(c['latitude'].split(',')) for c in get.calls] == [100, 100, 50]


# --- enrichment -----------------------------------------------------------

def test_stores_the_terrain_figure_not_the_watch_and_skips_no_gps(db, tmp_path, monkeypatch):
    # A hill: terrain rises 1 m per 50 m going north
    path = _garmin_db(tmp_path, monkeypatch, {1: _track(101), 2: None})
    get = FakeGet(height_at=lambda lat, lon: (lat - 51.9) / STEP_DEG)

    assert te.enrich_activities('u1', path, get=get) == 1
    row = db.query(ActivityElevation).one()
    assert row.activity_id == 1 and row.source == 'copernicus90'
    assert 18 <= row.gain_m <= 21 and row.loss_m == 0  # not the watch's 458
    assert row.min_m == 0

    # Already done: nothing fetched again
    get.calls.clear()
    assert te.enrich_activities('u1', path, get=get) == 0
    assert get.calls == []


def test_a_refusal_stops_the_run_and_the_next_one_picks_up(db, tmp_path, monkeypatch):
    path = _garmin_db(tmp_path, monkeypatch, {1: _track(20), 2: _track(20), 3: _track(20)})
    assert te.enrich_activities('u1', path, get=FakeGet(fail_on=2)) == 1
    assert te.enrich_activities('u1', path, get=FakeGet()) == 2
    assert db.query(ActivityElevation).count() == 3


def test_an_activity_whose_track_is_not_synced_yet_waits(db, tmp_path, monkeypatch):
    path = _garmin_db(tmp_path, monkeypatch, {1: _track(20)})
    conn = sqlite3.connect(str(path))
    conn.execute("DELETE FROM activity_trackpoints")
    conn.commit()
    conn.close()
    assert te.enrich_activities('u1', path, get=FakeGet()) == 0
    assert db.query(ActivityElevation).count() == 0


# --- readers: terrain figure or nothing -----------------------------------

def _store(db, activity_id, gain, loss):
    db.add(ActivityElevation(user_id='u1', activity_id=activity_id, gain_m=gain, loss_m=loss,
                             min_m=0, max_m=20, samples=100, source=te.SOURCE))
    db.commit()


def test_activity_lists_show_terrain_or_nothing(db, tmp_path, monkeypatch):
    _garmin_db(tmp_path, monkeypatch, {1: _track(20), 2: None})
    _store(db, 1, 80, 78)
    from garmin_router import GarminRouter
    router = GarminRouter(types.SimpleNamespace(id='u1', email=EMAIL), None)
    router._add_rowing = lambda conn, acts: None
    by_id = {a['id']: a for a in router.get_recent_activities(limit=5)}
    assert by_id[1]['elevation_gain'] == 80
    assert by_id[2]['elevation_gain'] is None  # not Garmin's 458


def test_recent_load_and_garmin_activities_never_use_the_watch(db, tmp_path, monkeypatch):
    path = _garmin_db(tmp_path, monkeypatch, {1: _track(20), 2: None})
    _store(db, 1, 80, 78)
    from mcp_handler import recent_load
    from datetime import date
    conn = sqlite3.connect(str(path))
    conn.execute("ALTER TABLE activity ADD COLUMN raw_json TEXT")
    acts = [a for d in recent_load(conn, 14, today=date(2026, 11, 15), user_id='u1')['days']
            for a in d['activities']]
    conn.close()
    with_gps, no_gps = acts
    assert with_gps['elevation_gain_m'] == 80 and with_gps['elevation_loss_m'] == 78
    assert 'elevation_gain_m' not in no_gps and 'elevation_loss_m' not in no_gps


def test_activity_report_has_no_elevation_line_without_terrain():
    from coaching_analysis_prompt import build_coaching_prompt
    summary = {'name': 'Run', 'type': 'running', 'date': '2026-11-10', 'start_time': '09:00:00',
               'distance_km': 6, 'duration_minutes': 30, 'moving_duration_minutes': 30,
               'avg_pace': '5:00/km', 'max_pace': '4:00/km', 'average_hr': 140, 'max_hr': 160,
               'avg_cadence': 170, 'max_cadence': 180, 'elevation_gain': None,
               'elevation_loss': None, 'aerobic_training_effect': 3, 'anaerobic_training_effect': 1,
               'location_name': 'Cork'}
    data = {'summary': summary, 'splits': [], 'hr_zones': {}, 'running_dynamics': None,
            'pace_hr_drift': None}
    ctx = {'athlete': None, 'current_goal': None, 'activity_intent': None}
    assert 'Elevation' not in build_coaching_prompt(data, ctx)
    summary.update(elevation_gain=80, elevation_loss=78)
    assert 'Elevation (terrain under the route): +80 m, -78 m' in build_coaching_prompt(data, ctx)


def test_the_backfill_waits_out_a_rate_limit_and_retries(db, tmp_path, monkeypatch):
    path = _garmin_db(tmp_path, monkeypatch, {1: _track(20), 2: _track(20)})
    get = FakeGet(fail_on=2)
    real = get.__call__

    def with_reason(*a, **k):
        r = real(*a, **k)
        r.json_body = {'reason': 'Minutely API request limit exceeded.'}
        if r.status_code == 429:
            err = requests.HTTPError('429')
            err.response = types.SimpleNamespace(status_code=429, json=lambda: r.json_body)
            def raise_for_status():
                raise err
            r.raise_for_status = raise_for_status
        return r
    slept = []
    n = te.enrich_activities('u1', path, get=with_reason, wait_on_limit=True,
                             per_point=0.0, sleep=slept.append)
    assert n == 2 and 60 in slept
