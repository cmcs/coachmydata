"""
Tests for rowing — erg and water metrics from Garmin's lap and trackpoint data.

Fixtures mirror real rowing_v2 / indoor_rowing rows: stroke data lives on the
laps' raw_json, water rows auto-lap every 500 m with a stub first lap, and an
unpaired erg's distance is 0 or a guess.
"""
import json
import sqlite3

import pytest

import rowing


@pytest.fixture
def conn():
    c = sqlite3.connect(':memory:')
    c.executescript("""
        CREATE TABLE activity (
            activity_id INTEGER, activity_type TEXT, activity_name TEXT, start_time_local TEXT,
            distance_meters REAL, duration_seconds REAL, moving_duration_seconds REAL,
            average_hr REAL, max_hr REAL, training_load REAL,
            elevation_gain REAL, elevation_loss REAL);
        CREATE TABLE activity_splits (
            activity_id INTEGER, split_number INTEGER, distance_meters REAL, duration_seconds REAL,
            average_hr REAL, max_hr REAL, total_strokes INTEGER, raw_json TEXT);
        CREATE TABLE activity_trackpoints (activity_id INTEGER, seq INTEGER, cadence INTEGER);
    """)
    yield c
    c.close()


def _lap(c, aid, n, dist, secs, spm, strokes, moving=None, stroke_dist=None, max_spm=None):
    raw = {'averageStrokeCadence': spm, 'maxStrokeCadence': max_spm or spm,
           'totalNumberOfStrokes': strokes, 'movingDuration': moving or secs}
    if stroke_dist:
        raw['averageStrokeDistance'] = stroke_dist
    c.execute('INSERT INTO activity_splits VALUES (?,?,?,?,?,?,?,?)',
              (aid, n, dist, secs, 140, 150, strokes, json.dumps(raw)))


def _activity(c, aid, atype, dist, secs, moving=None, when='2026-10-04 08:00'):
    c.execute('INSERT INTO activity VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
              (aid, atype, 'Row', when, dist, secs, moving, 150, 190, None, None, None))


class TestSplit:
    def test_formats_seconds_per_500m(self):
        assert rowing.split_500(2000, 500) == '2:05.0'
        assert rowing.split_500(500, 125.3) == '2:05.3'

    def test_no_distance_no_split(self):
        assert rowing.split_500(0, 1200) is None
        assert rowing.split_500(None, 1200) is None

    def test_implausible_split_is_dropped(self):
        # An unpaired erg "rowed" 1135 m in 57 minutes
        assert rowing.split_500(1135, 3416) is None
        assert rowing.split_500(5000, 400) is None  # 0:40/500m isn't rowing


class TestKind:
    def test_erg_and_water(self):
        assert rowing.row_kind('indoor_rowing') == 'erg'
        assert rowing.row_kind('rowing_v2') == 'water'
        assert rowing.row_kind('stand_up_paddleboarding_v2') is None
        assert rowing.row_kind('running') is None


class TestSessions:
    def test_water_row_uses_moving_time_and_drops_stub_lap(self, conn):
        _activity(conn, 1, 'rowing_v2', 1000, 900, moving=300)
        _lap(conn, 1, 1, 0.6, 2.6, 0, 0)                       # stub
        _lap(conn, 1, 2, 500, 150, 24, 60, stroke_dist=8.3, max_spm=30)
        _lap(conn, 1, 3, 500, 150, 28, 70, stroke_dist=7.1, max_spm=34)

        [s] = rowing.fetch_sessions(conn)
        assert s['kind'] == 'water'
        assert s['split'] == '2:30.0'          # 300 s moving over 1000 m
        assert s['spm'] == 26                  # time-weighted across the two real laps
        assert s['max_spm'] == 34
        assert s['strokes'] == 130
        assert s['moving_minutes'] == 5.0

        laps = rowing.laps_by_activity(conn, {1: 'water'})[1]
        assert [lap['lap'] for lap in laps] == [2, 3]
        assert laps[0]['split'] == '2:30.0' and laps[0]['stroke_distance_m'] == 8.3

    def test_unpaired_erg_has_rate_but_no_split(self, conn):
        _activity(conn, 2, 'indoor_rowing', 0, 1500)
        _lap(conn, 2, 1, 0, 1500, 23, 580, max_spm=31)

        [s] = rowing.fetch_sessions(conn)
        assert s['kind'] == 'erg'
        assert s['split'] is None and s['km'] is None
        assert (s['spm'], s['max_spm'], s['strokes']) == (23, 31, 580)

    def test_erg_distance_is_flagged_as_estimated(self, conn):
        _activity(conn, 3, 'indoor_rowing', 6000, 1500)
        _lap(conn, 3, 1, 0, 1500, 24, 600)
        [s] = rowing.fetch_sessions(conn)
        assert s['distance_estimated'] is True and s['km'] == 6.0
        assert s['split'] is None           # never a split from a guessed distance

    def test_rate_falls_back_to_trackpoint_cadence(self, conn):
        _activity(conn, 4, 'indoor_rowing', 0, 600)
        conn.executemany('INSERT INTO activity_trackpoints VALUES (4, ?, ?)',
                         [(i, 20 + i % 3) for i in range(30)])
        [s] = rowing.fetch_sessions(conn)
        assert s['spm'] == 21

    def test_partly_counted_strokes_give_no_total(self, conn):
        _activity(conn, 5, 'rowing_v2', 1000, 300, moving=300)
        _lap(conn, 5, 1, 500, 150, 24, 60)
        _lap(conn, 5, 2, 500, 150, 24, 0)
        [s] = rowing.fetch_sessions(conn)
        assert s['strokes'] is None

    def test_non_rowing_is_ignored(self, conn):
        _activity(conn, 6, 'running', 5000, 1500)
        assert rowing.fetch_sessions(conn) == []


class TestCoachTools:
    def test_recent_load_counts_rowing_time_and_only_measured_km(self, conn):
        from datetime import date
        from mcp_handler import recent_load
        _activity(conn, 1, 'rowing_v2', 1000, 900, moving=300, when='2026-10-04 08:00')
        _lap(conn, 1, 1, 500, 150, 24, 60)
        _lap(conn, 1, 2, 500, 150, 28, 70)
        _activity(conn, 2, 'indoor_rowing', 6000, 1800, when='2026-10-04 18:00')  # watch guess
        _lap(conn, 2, 1, 0, 1800, 22, 660)

        day = recent_load(conn, days=1, today=date(2026, 10, 4))['days'][0]
        assert day['row_minutes'] == 45
        assert day['row_km'] == 1.0            # the erg's estimated 6 km isn't counted
        water, erg = day['activities']
        assert water['row'] == {'kind': 'water', 'split': '2:30.0', 'spm': 26, 'max_spm': 28,
                                'distance_estimated': False}
        assert erg['row']['kind'] == 'erg' and erg['row']['distance_estimated'] is True

    def test_rowing_sessions_detail_has_laps(self, conn):
        from mcp_handler import rowing_sessions
        _activity(conn, 1, 'rowing_v2', 1000, 900, moving=300)
        _lap(conn, 1, 1, 500, 150, 24, 60)
        _lap(conn, 1, 2, 500, 150, 28, 70)
        detail = rowing_sessions(conn, {'activity_id': '1'})
        assert detail['kind'] == 'water' and len(detail['laps']) == 2
        assert rowing_sessions(conn, {'activity_id': '99'})['error']


class TestCoachPrompt:
    @pytest.fixture
    def prompt_for(self, monkeypatch, tmp_path):
        import coaching_prompt
        monkeypatch.setattr(coaching_prompt, '_get_app_context', lambda uid: {})
        monkeypatch.setattr(coaching_prompt, 'CUSTOM_PROMPT_FILE', tmp_path / 'custom_prompt.txt')

        def build(sport, custom=None):
            monkeypatch.setattr(coaching_prompt, '_primary_sport', lambda uid: sport)
            if custom is not None:
                (tmp_path / 'custom_prompt.txt').write_text(custom)
            return coaching_prompt.get_system_message(user_name='Aine', user_id='u1')
        return build

    def test_runner_gets_the_running_coach(self, prompt_for):
        prompt = prompt_for('running')
        assert prompt.startswith('You are an expert running coach')
        assert '**Primary Sport: Running**' in prompt

    def test_rower_gets_the_rowing_coach(self, prompt_for):
        prompt = prompt_for('rowing')
        assert prompt.startswith('You are an expert rowing coach')
        assert '**Primary Sport: Rowing**' in prompt
        assert 'Never quote, derive or guess an erg split' in prompt
        assert 'Primary Sport: Running' not in prompt

    def test_old_custom_prompt_still_tells_a_rower_their_sport(self, prompt_for):
        prompt = prompt_for('rowing', custom='You are a running coach for {athlete_name}.')
        assert prompt.startswith('You are an expert rowing coach')
        assert prompt.endswith('You are a running coach for Aine.')

    def test_custom_prompt_with_sport_focus_is_left_alone(self, prompt_for):
        prompt = prompt_for('rowing', custom='Coach {athlete_name}.\n{sport_focus}')
        assert prompt.startswith('Coach Aine.\n# Your Focus')

    def test_runner_custom_prompt_unchanged(self, prompt_for):
        assert prompt_for('running', custom='Hi {athlete_name}') == 'Hi Aine'
