"""
Tests for run_volume — running km by week, by month per year, and year to date.
"""
import sqlite3
from datetime import date

import pytest

import run_volume

TODAY = date(2026, 10, 24)   # a Saturday


@pytest.fixture
def conn():
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, '
              'start_time_local TEXT, distance_meters REAL)')
    yield c
    c.close()


def _add(c, when, km, atype='running'):
    n = c.execute('SELECT COUNT(*) FROM activity').fetchone()[0]
    c.execute('INSERT INTO activity VALUES (?,?,?,?)', (n + 1, atype, when, km * 1000))


class TestWeeks:
    def test_weeks_run_monday_to_sunday_by_local_time(self, conn):
        _add(conn, '2026-10-18 23:30:00', 10)   # Sunday night: last week
        _add(conn, '2026-10-19 06:00:00', 6)    # Monday morning: this week
        _add(conn, '2026-10-24 12:47:00', 6.7)
        v = run_volume.run_volume(conn, TODAY, weeks=2)
        assert v['weeks'] == [{'start': '2026-10-12', 'km': 10.0, 'runs': 1},
                              {'start': '2026-10-19', 'km': 12.7, 'runs': 2}]

    def test_a_week_without_runs_is_zero_not_missing(self, conn):
        _add(conn, '2026-10-01 08:00:00', 5)
        v = run_volume.run_volume(conn, TODAY, weeks=4)
        assert [w['km'] for w in v['weeks']] == [5.0, 0, 0, 0]

    def test_treadmill_and_trail_count_walks_and_rowing_do_not(self, conn):
        _add(conn, '2026-10-20 08:00:00', 5, 'treadmill_running')
        _add(conn, '2026-10-21 08:00:00', 8, 'trail_running')
        _add(conn, '2026-10-22 08:00:00', 12, 'hiking')
        _add(conn, '2026-10-22 18:00:00', 4, 'walking')
        _add(conn, '2026-10-23 08:00:00', 10, 'rowing_v2')
        [week] = run_volume.run_volume(conn, TODAY, weeks=1)['weeks']
        assert week == {'start': '2026-10-19', 'km': 13.0, 'runs': 2}


class TestMonths:
    def test_months_before_the_data_and_still_to_come_are_none(self, conn):
        _add(conn, '2025-08-06 16:00:00', 3, 'walking')   # Garmin data starts here
        _add(conn, '2025-09-10 08:00:00', 10)
        _add(conn, '2026-10-05 08:00:00', 7)
        m = run_volume.run_volume(conn, TODAY, years=2)['months']
        assert m['2025'][:7] == [None] * 7
        assert m['2025'][7:] == [0.0, 10.0, 0.0, 0.0, 0.0]
        assert m['2026'][9] == 7.0
        assert m['2026'][10:] == [None, None]


class TestYearToDate:
    def test_each_year_counts_to_the_same_date(self, conn):
        _add(conn, '2024-01-02 08:00:00', 1)
        _add(conn, '2025-10-24 20:00:00', 10)   # same date: counts
        _add(conn, '2025-10-25 08:00:00', 20)   # a day later: doesn't
        _add(conn, '2026-03-01 08:00:00', 8)
        ytd = run_volume.run_volume(conn, TODAY, years=3)['ytd']
        assert ytd == {'2024': 1.0, '2025': 10.0, '2026': 8.0}

    def test_29_february_compares_with_28_february(self, conn):
        _add(conn, '2027-01-02 08:00:00', 5)
        _add(conn, '2027-02-28 08:00:00', 5)
        _add(conn, '2028-02-29 08:00:00', 6)
        ytd = run_volume.run_volume(conn, date(2028, 2, 29), years=2)['ytd']
        assert ytd == {'2027': 10.0, '2028': 6.0}

    def test_a_partial_first_year_has_no_year_to_date(self, conn):
        _add(conn, '2025-08-06 16:00:00', 5)
        _add(conn, '2026-02-01 08:00:00', 9)
        ytd = run_volume.run_volume(conn, TODAY, years=2)['ytd']
        assert ytd == {'2026': 9.0}

    def test_the_current_year_counts_even_when_the_data_starts_in_it(self, conn):
        _add(conn, '2026-06-01 08:00:00', 4)
        assert run_volume.run_volume(conn, TODAY, years=1)['ytd'] == {'2026': 4.0}


def test_no_activities_at_all(conn):
    v = run_volume.run_volume(conn, TODAY, weeks=2, years=1)
    assert [w['km'] for w in v['weeks']] == [0, 0]
    assert v['ytd'] == {'2026': 0}


class _User:
    email = 'runner@example.com'


def test_coach_tool_returns_what_the_charts_read(tmp_path, monkeypatch):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    from paths import garmin_db_for
    path = garmin_db_for(_User.email)
    path.parent.mkdir(parents=True)
    c = sqlite3.connect(path)
    c.execute('CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, '
              'start_time_local TEXT, distance_meters REAL)')
    _add(c, f'{date.today()} 08:00:00', 5)
    _add(c, '2025-03-01 08:00:00', 10)
    c.commit()

    from mcp_handler import MCPHandler
    result = MCPHandler(_User(), None).execute_tool('run_volume_history', {'weeks': 500, 'years': 'x'})

    assert len(result['weeks']) == 16 and len(result['months']) == 3   # bad input falls back to defaults
    assert result == run_volume.run_volume(c, date.today())
    c.close()


class TestWeekRunKm:
    def test_counts_runs_and_treadmill_from_monday_planned_or_not(self, conn):
        _add(conn, '2026-10-18 23:30:00', 10)                       # last Sunday
        _add(conn, '2026-10-19 06:00:00', 6)                        # Monday
        _add(conn, '2026-10-21 18:00:00', 5.25, 'treadmill_running')
        _add(conn, '2026-10-22 08:00:00', 8, 'trail_running')       # not Run or Treadmill
        _add(conn, '2026-10-23 08:00:00', 20, 'cycling')
        _add(conn, '2026-10-24 09:00:00', 4, 'walking')
        assert run_volume.week_run_km(conn, TODAY) == 11.2

    def test_no_runs_is_zero(self, conn):
        assert run_volume.week_run_km(conn, TODAY) == 0


class TestPrevFourWeekRunKm:
    def test_averages_the_four_weeks_before_this_one(self, conn):
        _add(conn, '2026-09-20 08:00:00', 99)    # Sunday before the four weeks
        _add(conn, '2026-09-21 08:00:00', 10)    # week 1 (Mon 21 Sep)
        _add(conn, '2026-09-30 08:00:00', 12)    # week 2
        _add(conn, '2026-10-06 08:00:00', 8)     # week 3
        _add(conn, '2026-10-07 08:00:00', 6, 'walking')
        _add(conn, '2026-10-18 23:30:00', 14)    # week 4 ends Sunday 18 Oct
        _add(conn, '2026-10-19 06:00:00', 30)    # this week: not counted
        assert run_volume.prev_four_week_run_km(conn, TODAY) == 11.0

    def test_a_week_off_counts_as_zero(self, conn):
        _add(conn, '2026-10-12 08:00:00', 20)
        assert run_volume.prev_four_week_run_km(conn, TODAY) == 5.0
