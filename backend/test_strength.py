"""
Tests for strength — Garmin strength sets to per-session and per-exercise history.

Fixtures mirror real activity_exercise_sets rows: weight in grams, rests as
rows with no category, UNKNOWN sets with no name, timed sets with no reps.
"""
import sqlite3
from datetime import date

import pytest

import strength

TODAY = date(2026, 10, 6)


@pytest.fixture
def conn():
    c = sqlite3.connect(':memory:')
    c.executescript("""
        CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, start_time_local TEXT,
                               duration_seconds REAL);
        CREATE TABLE activity_exercise_sets (activity_id INTEGER, set_number INTEGER,
            exercise_name TEXT, exercise_category TEXT, reps INTEGER, weight REAL,
            duration_seconds REAL, raw_json TEXT);
    """)
    yield c
    c.close()


def _session(c, aid, day, sets, atype='strength_training'):
    c.execute('INSERT INTO activity VALUES (?,?,?,?)', (aid, atype, f'{day} 18:00:00', 1800))
    for n, (cat, name, reps, grams, secs) in enumerate(sets, 1):
        c.execute('INSERT INTO activity_exercise_sets VALUES (?,?,?,?,?,?,?,?)',
                  (aid, n, name, cat, reps, grams, secs, '{}'))


PRESS = ('BENCH_PRESS', 'DUMBBELL_FLOOR_PRESS')
REST = (None, None, None, None, 60)


class TestSessions:
    def test_grams_to_kg_and_rests_dropped(self, conn):
        _session(conn, 1, '2026-10-01', [(*PRESS, 15, 10000, 40), REST, (*PRESS, 16, 10000, 42)])
        [s] = strength.sessions(conn, today=TODAY)
        [ex] = s['exercises']
        assert ex['name'] == 'Dumbbell Floor Press'
        assert ex['sets'] == [{'reps': 15, 'kg': 10.0, 'seconds': None},
                              {'reps': 16, 'kg': 10.0, 'seconds': None}]

    def test_unknown_sets_dropped_and_timed_holds_kept(self, conn):
        _session(conn, 1, '2026-10-01', [('UNKNOWN', None, 8, 110000, 30),
                                         ('PLANK', 'SIDE_PLANK_WITH_LEG_LIFT', None, None, 45)])
        [s] = strength.sessions(conn, today=TODAY)
        assert [e['name'] for e in s['exercises']] == ['Side Plank with Leg Lift']
        assert s['exercises'][0]['sets'] == [{'reps': None, 'kg': None, 'seconds': 45}]

    def test_only_strength_activities(self, conn):
        _session(conn, 1, '2026-10-01', [(*PRESS, 10, 10000, 30)], atype='running')
        assert strength.sessions(conn, today=TODAY) == []


class TestProgress:
    def test_last_and_best_per_exercise(self, conn):
        _session(conn, 1, '2026-09-20', [(*PRESS, 12, 12500, 40)])
        _session(conn, 2, '2026-10-01', [(*PRESS, 16, 10000, 40), (*PRESS, 15, 10000, 40)])
        [p] = strength.exercise_progress(conn, today=TODAY)
        assert p['last_date'] == '2026-10-01'
        assert p['last_sets'][0] == {'reps': 16, 'kg': 10.0, 'seconds': None}
        assert p['best_set'] == {'reps': 12, 'kg': 12.5, 'seconds': None, 'date': '2026-09-20'}
        assert (p['sessions'], p['sessions_last_4_weeks']) == (2, 2)

    def test_history_reports_a_long_gap(self, conn):
        _session(conn, 1, '2026-05-05', [('PLANK', 'PLANK', None, None, 60)])
        h = strength.strength_history(conn, days=90, today=TODAY)
        assert h['sessions'] == [] and h['last_session_date'] == '2026-05-05'
        assert h['days_since_last_session'] == 154
        assert h['exercises'][0]['name'] == 'Plank'

    def test_known_exercises_and_counts(self, conn):
        _session(conn, 1, '2026-10-01', [(*PRESS, 10, 10000, 30), (*PRESS, 10, 10000, 30),
                                         ('ROW', 'DUMBBELL_ROW', 10, 13000, 30), REST])
        assert strength.known_exercises(conn) == ['Dumbbell Floor Press', 'Dumbbell Row']
        assert strength.sessions_between(conn, date(2026, 9, 28), TODAY) == 1


class TestCatalog:
    def test_resolve_is_case_insensitive_and_rejects_unknown(self):
        assert strength.resolve('dumbbell floor press')['exercise'] == 'DUMBBELL_FLOOR_PRESS'
        assert strength.resolve('Moon Squat') is None
