"""
The activity view: stats, route, hourly weather (Open-Meteo, in app.db),
wind along the route, Garmin's own reading as a footnote, and the saved
coaching report. garmin.db is only read.
"""
import json
import sqlite3
from datetime import date, datetime, timedelta

import pytest
import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import activity_detail as ad
import database
import weather_enrichment
from database import Base
from models import ActivityReport, ActivityWeather, User, UserSettings

RUN = 101      # outdoor run, 14:10-14:50 local (13:10 UTC), heading due north
TREADMILL = 102


def _create_garmin_db(path, points=None):
    conn = sqlite3.connect(path)
    conn.executescript('''
        CREATE TABLE activity (activity_id INTEGER PRIMARY KEY, activity_name TEXT, activity_type TEXT,
            start_time_local TEXT, start_time_gmt TEXT, duration_seconds REAL,
            elapsed_duration_seconds REAL, moving_duration_seconds REAL, distance_meters REAL,
            average_hr REAL, max_hr REAL, elevation_gain REAL, calories REAL, location_name TEXT,
            start_latitude REAL, start_longitude REAL);
        CREATE TABLE activity_trackpoints (activity_id INTEGER, seq INTEGER, timestamp_utc TEXT,
            latitude REAL, longitude REAL);
        CREATE TABLE activity_weather (activity_id INTEGER PRIMARY KEY, temperature REAL,
            apparent_temperature REAL, humidity REAL, wind_speed REAL, wind_direction INTEGER,
            weather_type TEXT, raw_json TEXT);
    ''')
    # Summer time: local is UTC+1
    conn.execute('INSERT INTO activity VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                 (RUN, 'Lunch run', 'running', '2026-07-01 14:10:00', '2026-07-01 13:10:00',
                  2400, 2400, 2400, 8000, 150, 170, 40, 600, 'Cork', 51.9, -8.47))
    conn.execute('INSERT INTO activity VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                 (TREADMILL, 'Treadmill', 'treadmill_running', '2026-07-02 08:00:00',
                  '2026-07-02 07:00:00', 1800, 1800, 1800, 5000, 140, 160, 0, 300, None, None, None))
    start = datetime(2026, 7, 1, 13, 10)
    points = points or [((start + timedelta(minutes=2 * i)).strftime('%Y-%m-%dT%H:%M:%S'),
                         51.9 + i * 0.001, -8.47) for i in range(21)]
    conn.executemany('INSERT INTO activity_trackpoints VALUES (?, ?, ?, ?, ?)',
                     [(RUN, i, ts, lat, lon) for i, (ts, lat, lon) in enumerate(points)])
    conn.execute('INSERT INTO activity_weather VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                 (RUN, 59.0, 57.0, 70.0, 10.0, 0, 'Cloudy',
                  json.dumps({'weatherStationDTO': {'name': 'Cork Airport'}})))
    conn.commit()
    conn.close()


def _schema_and_rows(path):
    conn = sqlite3.connect(path)
    try:
        return (conn.execute('SELECT sql FROM sqlite_master ORDER BY name').fetchall(),
                conn.execute('SELECT * FROM activity_weather').fetchall())
    finally:
        conn.close()


@pytest.fixture
def garmin_db(tmp_path):
    path = tmp_path / 'garmin.db'
    _create_garmin_db(path)
    return path


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    s = Session()
    s.add(User(id='u1', email='a@example.com', name='A'))
    s.commit()
    yield s
    s.close()


def _open_meteo(day='2026-07-01', temp=15.0, wind_dir=0, wind=20.0):
    """A day of Open-Meteo hourly data in local time, as the API returns it"""
    return {'hourly': {
        'time': [f'{day}T{h:02d}:00' for h in range(24)],
        'temperature_2m': [temp] * 24,
        'apparent_temperature': [temp - 2] * 24,
        'relative_humidity_2m': [80] * 24,
        'wind_speed_10m': [wind] * 24,
        'wind_direction_10m': [wind_dir] * 24,
        'wind_gusts_10m': [wind * 1.5] * 24,
        'precipitation': [0.2] * 24,
        'weather_code': [61] * 24,
    }}


@pytest.fixture
def meteo(monkeypatch):
    """Stubs Open-Meteo (also as .get, for functions that take one);
    .payload is what it returns, .calls what was asked"""
    class Fake:
        payload = _open_meteo()
        calls = []
        fail = False

        @staticmethod
        def get(url, params, timeout):
            Fake.calls.append(params)
            if Fake.fail:
                raise requests.ConnectionError('offline')
            return type('R', (), {'raise_for_status': lambda self: None,
                                  'json': lambda self: Fake.payload})()

    monkeypatch.setattr(weather_enrichment.requests, 'get', Fake.get)
    Fake.calls = []
    return Fake


class TestHours:
    def test_one_request_gives_the_hour_and_the_hours_around_it(self, db, garmin_db, meteo):
        weather_enrichment.enrich_activities('u1', garmin_db, today=date(2026, 7, 20), get=meteo.get)
        row = db.query(ActivityWeather).filter_by(activity_id=RUN).one()
        assert [h['time'] for h in row.hours] == ['2026-07-01T13:00', '2026-07-01T14:00', '2026-07-01T15:00']
        assert row.hours[0]['gust_kmh'] == 30.0
        assert row.observed_at == datetime(2026, 7, 1, 15)  # 14:30 midpoint rounds to 15:00
        assert len(meteo.calls) == 1

    def test_a_run_over_midnight_asks_for_both_days(self, db, tmp_path, meteo):
        path = tmp_path / 'late.db'
        _create_garmin_db(path)
        conn = sqlite3.connect(path)
        conn.execute("UPDATE activity SET start_time_local = '2026-07-01 23:30:00' WHERE activity_id = ?", (RUN,))
        conn.commit()
        conn.close()
        weather_enrichment.enrich_activities('u1', path, today=date(2026, 7, 20), get=meteo.get)
        assert (meteo.calls[0]['start_date'], meteo.calls[0]['end_date']) == ('2026-07-01', '2026-07-02')

    def test_an_old_row_gets_its_hours_when_opened(self, db, garmin_db, meteo):
        db.add(ActivityWeather(user_id='u1', activity_id=RUN, temperature_c=14.0, source='archive',
                               observed_at=datetime(2026, 7, 1, 15)))
        db.commit()
        weather = weather_enrichment.ensure_hours('u1', garmin_db, RUN)
        assert weather['hours'] and len(meteo.calls) == 1
        assert db.query(ActivityWeather).count() == 1

    def test_hours_are_fetched_once(self, db, garmin_db, meteo):
        first = weather_enrichment.ensure_hours('u1', garmin_db, RUN)
        meteo.fail = True
        assert weather_enrichment.ensure_hours('u1', garmin_db, RUN) == first
        assert len(meteo.calls) == 1

    def test_a_network_error_keeps_the_old_row(self, db, garmin_db, meteo):
        db.add(ActivityWeather(user_id='u1', activity_id=RUN, temperature_c=14.0, source='archive',
                               observed_at=datetime(2026, 7, 1, 15)))
        db.commit()
        meteo.fail = True
        weather = weather_enrichment.ensure_hours('u1', garmin_db, RUN)
        assert weather['temperature_c'] == 14.0 and weather['hours'] is None

    def test_no_location_no_call(self, db, garmin_db, meteo):
        assert weather_enrichment.ensure_hours('u1', garmin_db, TREADMILL) is None
        assert meteo.calls == []


class TestActivityDetail:
    def test_summary_and_route(self, db, garmin_db, meteo):
        d = ad.activity_detail(garmin_db, RUN, 'u1')
        assert d['summary']['distance_km'] == 8.0
        assert d['summary']['pace_sec_per_km'] == 300
        assert len(d['route']) == 21
        assert d['route'][0] == [51.9, -8.47]

    def test_hours_marked_during_and_headline(self, db, garmin_db, meteo):
        weather = ad.activity_detail(garmin_db, RUN, 'u1')['weather']
        assert [h['label'] for h in weather['hours']] == ['13:00', '14:00', '15:00']
        assert [h['during'] for h in weather['hours']] == [False, True, False]
        assert weather['headline'] == 1  # the only hour while out

    def test_headline_is_the_warmest_hour_while_out(self):
        hours = [{'time': f'2024-06-02T{h:02d}:00', 'temp_c': t, 'code': c}
                 for h, t, c in [(7, 12.5, 0), (8, 15.4, 0), (10, 18.0, 1), (12, 20.1, 2), (13, 20.9, 0)]]
        weather = ad._mark_hours({'hours': hours, 'conditions': 'Mainly clear'},
                                 '2024-06-02 08:16:00', 14223)
        assert weather['headline'] == 3  # 12:00, not 13:00, after the finish at 12:13
        assert weather['conditions'] == 'Partly cloudy'

    def test_running_into_the_wind_is_a_headwind(self, db, garmin_db, meteo):
        # Route heads north; wind FROM the north is straight into it. GPS
        # times are UTC, the hours local: the offset has to line them up
        meteo.payload = _open_meteo(wind_dir=0, wind=20.0)
        wind = ad.activity_detail(garmin_db, RUN, 'u1')['wind']
        assert len(wind) == 20
        assert all(w == pytest.approx(20.0, abs=0.1) for w in wind)

    def test_wind_from_behind_is_a_tailwind(self, db, garmin_db, meteo):
        meteo.payload = _open_meteo(wind_dir=180, wind=20.0)
        wind = ad.activity_detail(garmin_db, RUN, 'u1')['wind']
        assert all(w == pytest.approx(-20.0, abs=0.1) for w in wind)

    def test_garmin_reading_converted_from_f_and_mph(self, db, garmin_db, meteo):
        g = ad.activity_detail(garmin_db, RUN, 'u1')['garmin_weather']
        assert (g['temp_c'], g['wind_kmh'], g['station']) == (15.0, 16, 'Cork Airport')

    def test_garmin_db_is_never_written(self, db, garmin_db, meteo):
        before = _schema_and_rows(garmin_db)
        ad.activity_detail(garmin_db, RUN, 'u1')
        assert _schema_and_rows(garmin_db) == before

    def test_indoor_has_no_map_weather_or_wind(self, db, garmin_db, meteo):
        d = ad.activity_detail(garmin_db, TREADMILL, 'u1')
        assert d['route'] is None and d['weather'] is None and d['wind'] is None
        assert meteo.calls == []

    def test_weather_failure_still_shows_the_activity(self, db, garmin_db, meteo):
        meteo.fail = True
        d = ad.activity_detail(garmin_db, RUN, 'u1')
        assert d['weather'] is None and d['wind'] is None and d['route']

    def test_unknown_activity(self, db, garmin_db, meteo):
        assert ad.activity_detail(garmin_db, 555, 'u1') is None

    def test_long_tracks_are_thinned(self, db, tmp_path, meteo):
        path = tmp_path / 'long.db'
        _create_garmin_db(path, points=[('2026-07-01T13:20:00', 51.9 + i * 1e-5, -8.47) for i in range(5000)])
        route = ad.activity_detail(path, RUN, 'u1')['route']
        assert len(route) == ad.MAX_ROUTE_POINTS + 1
        assert route[-1][0] == pytest.approx(51.9 + 4999 * 1e-5)


class TestPace:
    """Pace per segment colours the route by default"""
    @staticmethod
    def _track(steps):
        """North-going track: (seconds, metres) per step from 51.9, -8.47"""
        t, lat, out = datetime(2026, 7, 1, 13, 10), 51.9, []
        out.append((round(lat, 6), -8.47, t))
        for secs, metres in steps:
            t += timedelta(seconds=secs)
            lat += metres / 111195
            out.append((round(lat, 6), -8.47, t))
        return out

    def test_steady_pace(self):
        paces = ad._pace_along(self._track([(30, 100)] * 20))  # 100 m every 30 s = 5:00/km
        assert len(paces) == 20
        assert all(p == pytest.approx(300, abs=2) for p in paces)

    def test_faster_stretch_shows_as_faster(self):
        paces = ad._pace_along(self._track([(30, 100)] * 10 + [(20, 100)] * 10))
        assert paces[1] == pytest.approx(300, abs=2)
        assert paces[-2] == pytest.approx(200, abs=2)

    def test_standing_still_is_not_a_pace(self):
        paces = ad._pace_along(self._track([(30, 100)] * 5 + [(120, 0)] * 6 + [(30, 100)] * 5))
        assert paces[8] is None
        assert paces[0] is not None and paces[-1] is not None

    def test_no_times_no_pace(self):
        assert ad._pace_along([(51.9, -8.47, None), (51.901, -8.47, None)]) is None

    def test_in_the_detail(self, db, garmin_db, meteo):
        d = ad.activity_detail(garmin_db, RUN, 'u1')
        assert len(d['pace']) == len(d['route']) - 1
        # 0.001 degrees of latitude (111 m) every 2 minutes
        assert d['pace'][5] == pytest.approx(120 / 0.1112, abs=3)

    def test_indoor_has_no_pace(self, db, garmin_db, meteo):
        assert ad.activity_detail(garmin_db, TREADMILL, 'u1')['pace'] is None


class TestHeartRate:
    """HR per segment and Garmin's zones colour the route under HR"""
    def test_segment_hr_is_the_mean_of_its_ends(self):
        assert ad._hr_along([140, 150, None, 160]) == [145, 150, 160]

    def test_no_hr_at_all(self):
        assert ad._hr_along([None, None, None]) is None

    @staticmethod
    def _zones_db(rows):
        conn = sqlite3.connect(':memory:')
        conn.execute('CREATE TABLE hr_zones (id INTEGER PRIMARY KEY, raw_json TEXT)')
        for sport, z1 in rows:
            conn.execute('INSERT INTO hr_zones (raw_json) VALUES (?)', (json.dumps({
                'sport': sport, 'zone1Floor': z1, 'zone2Floor': z1 + 17, 'zone3Floor': z1 + 35,
                'zone4Floor': z1 + 53, 'zone5Floor': z1 + 71}),))
        return conn

    def test_zones_for_the_sport(self):
        conn = self._zones_db([('DEFAULT', 90), ('RUNNING', 91), ('CYCLING', 89)])
        assert ad._hr_zones(conn, 'running') == [91, 108, 126, 144, 162]
        assert ad._hr_zones(conn, 'trail_running')[0] == 91
        assert ad._hr_zones(conn, 'road_biking')[0] == 89
        assert ad._hr_zones(conn, 'walking')[0] == 90

    def test_no_zones_table(self):
        assert ad._hr_zones(sqlite3.connect(':memory:'), 'running') is None

    def test_track_without_hr_column(self, db, garmin_db, meteo):
        d = ad.activity_detail(garmin_db, RUN, 'u1')
        assert d['hr'] is None and d['hr_zones'] is None

    def test_hr_in_the_detail(self, db, tmp_path, meteo):
        path = tmp_path / 'hr.db'
        _create_garmin_db(path)
        conn = sqlite3.connect(path)
        conn.execute('ALTER TABLE activity_trackpoints ADD COLUMN heart_rate_bpm INTEGER')
        conn.execute('UPDATE activity_trackpoints SET heart_rate_bpm = 120 + seq')
        conn.commit()
        conn.close()
        d = ad.activity_detail(path, RUN, 'u1')
        assert len(d['hr']) == len(d['route']) - 1
        assert d['hr'][0] == 120  # mean of 120 and 121, rounded half to even


class TestWeatherInThePrompt:
    def test_hours_and_headwind_summary(self, db, garmin_db, meteo):
        from coaching_analysis_prompt import weather_section
        text = weather_section(ad.activity_detail(garmin_db, RUN, 'u1'))
        assert '* 14:00: 15.0°C' in text
        assert '100% of the route was into the wind' in text


@pytest.fixture
def client(db, garmin_db, meteo, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'SessionLocal', database.SessionLocal)
    db.add(UserSettings(user_id='u1', garmin_email='a@example.com', garmin_data_dir='x'))
    db.commit()
    monkeypatch.setattr(app_module, 'get_current_user', lambda: db.get(User, 'u1'))
    monkeypatch.setattr(app_module, 'garmin_db_for', lambda email: garmin_db)

    reports = []

    class FakeHandler:
        def __init__(self, user, settings):
            pass

        def execute_tool(self, name, tool_input):
            reports.append(tool_input)
            return {'summary': f'report {len(reports)}', 'went_well': [], 'model': 'claude-sonnet-5-5',
                    'weather_source': 'Open-Meteo', 'extracted_data_path': 'x'}

    import mcp_handler
    monkeypatch.setattr(mcp_handler, 'MCPHandler', FakeHandler)
    app_module.app.config['TESTING'] = True
    with app_module.app.test_client() as c:
        c.reports = reports
        yield c


class TestEndpoints:
    def test_detail_never_makes_a_report(self, client):
        data = client.get(f'/api/activities/{RUN}/detail').get_json()
        assert data['summary']['name'] == 'Lunch run'
        assert data['report'] is None
        assert client.reports == []

    def test_report_is_saved_shown_again_and_replaced_on_regenerate(self, client, db):
        made = client.post(f'/api/activities/{RUN}/coaching-report', json={}).get_json()
        assert made['summary'] == 'report 1' and made['model'] == 'claude-sonnet-5-5'
        assert made['weather_source'] == 'Open-Meteo'
        assert 'extracted_data_path' not in made

        assert client.get(f'/api/activities/{RUN}/detail').get_json()['report']['summary'] == 'report 1'

        client.post(f'/api/activities/{RUN}/coaching-report', json={})
        assert client.get(f'/api/activities/{RUN}/detail').get_json()['report']['summary'] == 'report 2'
        assert db.query(ActivityReport).count() == 1

    def test_unknown_activity_is_404(self, client):
        assert client.get('/api/activities/555/detail').status_code == 404
