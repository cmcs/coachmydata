"""
Tests for row_volume — rowing hours by week, by month per year, and year to date.
"""
import sqlite3
from datetime import date

import pytest

import row_volume

TODAY = date(2026, 10, 24)   # a Saturday


@pytest.fixture
def conn():
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, '
              'start_time_local TEXT, distance_meters REAL, duration_seconds REAL)')
    yield c
    c.close()


def _add(c, when, minutes, atype='rowing_v2', km=0):
    n = c.execute('SELECT COUNT(*) FROM activity').fetchone()[0]
    c.execute('INSERT INTO activity VALUES (?,?,?,?,?)', (n + 1, atype, when, km * 1000, minutes * 60))


class TestWeeks:
    def test_weeks_run_monday_to_sunday_by_local_time(self, conn):
        _add(conn, '2026-10-18 23:30:00', 60)                    # Sunday night: last week
        _add(conn, '2026-10-19 06:00:00', 45, 'indoor_rowing')   # Monday morning: this week
        _add(conn, '2026-10-24 08:00:00', 90, km=12.5)
        v = row_volume.row_volume(conn, TODAY, weeks=2)
        assert v['weeks'] == [
            {'start': '2026-10-12', 'hours': 1.0, 'erg_hours': 0, 'water_hours': 1.0,
             'water_km': 0, 'sessions': 1},
            {'start': '2026-10-19', 'hours': 2.25, 'erg_hours': 0.75, 'water_hours': 1.5,
             'water_km': 12.5, 'sessions': 2},
        ]

    def test_erg_distance_is_never_counted_as_water_km(self, conn):
        _add(conn, '2026-10-20 18:00:00', 60, 'indoor_rowing', km=11)   # an unpaired watch's guess
        [week] = row_volume.row_volume(conn, TODAY, weeks=1)['weeks']
        assert week['erg_hours'] == 1.0
        assert week['water_km'] == 0

    def test_a_week_without_rowing_is_zero_not_missing(self, conn):
        _add(conn, '2026-10-01 08:00:00', 60)
        v = row_volume.row_volume(conn, TODAY, weeks=4)
        assert [w['hours'] for w in v['weeks']] == [1.0, 0, 0, 0]

    def test_running_and_other_sports_do_not_count(self, conn):
        _add(conn, '2026-10-20 08:00:00', 40, 'running', km=8)
        _add(conn, '2026-10-21 08:00:00', 30, 'strength_training')
        _add(conn, '2026-10-22 08:00:00', 30, 'rowing')   # older water type
        [week] = row_volume.row_volume(conn, TODAY, weeks=1)['weeks']
        assert week['hours'] == 0.5
        assert week['sessions'] == 1


class TestMonths:
    def test_months_before_the_data_and_still_to_come_are_none(self, conn):
        _add(conn, '2025-08-06 16:00:00', 30, 'walking')   # Garmin data starts here
        _add(conn, '2025-09-10 08:00:00', 90)
        _add(conn, '2026-10-05 08:00:00', 30, 'indoor_rowing')
        m = row_volume.row_volume(conn, TODAY, years=2)['months']
        assert m['2025'][:7] == [None] * 7
        assert m['2025'][7:] == [0.0, 1.5, 0.0, 0.0, 0.0]
        assert m['2026'][9] == 0.5
        assert m['2026'][10:] == [None, None]


class TestYearToDate:
    def test_each_year_counts_to_the_same_date(self, conn):
        _add(conn, '2024-01-02 08:00:00', 60, km=10)
        _add(conn, '2025-10-24 20:00:00', 120, 'indoor_rowing')   # same date: counts
        _add(conn, '2025-10-25 08:00:00', 60)                     # a day later: doesn't
        _add(conn, '2026-03-01 08:00:00', 30, km=5)
        v = row_volume.row_volume(conn, TODAY, years=3)
        assert v['ytd'] == {'2024': 1.0, '2025': 2.0, '2026': 0.5}
        assert v['ytd_water_km'] == {'2024': 10.0, '2025': 0, '2026': 5.0}

    def test_a_partial_first_year_has_no_year_to_date(self, conn):
        _add(conn, '2025-09-14 08:00:00', 60)
        _add(conn, '2026-02-01 08:00:00', 60)
        v = row_volume.row_volume(conn, TODAY, years=2)
        assert list(v['ytd']) == ['2026']


class _User:
    email = 'rower@example.com'


def test_coach_tool_returns_what_the_charts_read(tmp_path, monkeypatch):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    from paths import garmin_db_for
    path = garmin_db_for(_User.email)
    path.parent.mkdir(parents=True)
    c = sqlite3.connect(path)
    c.execute('CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, '
              'start_time_local TEXT, distance_meters REAL, duration_seconds REAL)')
    _add(c, f'{date.today()} 08:00:00', 90, km=12)
    _add(c, '2025-03-01 08:00:00', 45, 'indoor_rowing')
    c.commit()

    from mcp_handler import MCPHandler
    result = MCPHandler(_User(), None).execute_tool('row_volume_history', {'weeks': 500, 'years': 'x'})

    assert len(result['weeks']) == 16 and len(result['months']) == 3   # bad input falls back to defaults
    assert result == row_volume.row_volume(c, date.today())
    c.close()
