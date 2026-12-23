"""
Tests for recovery_trends — HRV, overnight HR and resting HR night by night and week by week.
"""
import json
import sqlite3
from datetime import date

import pytest

import recovery_trends

TODAY = date(2026, 10, 25)   # a Sunday


def _schema(c):
    c.execute('CREATE TABLE hrv (calendar_date TEXT, last_night_avg REAL, weekly_avg REAL, '
              'baseline_low REAL, baseline_upper REAL, status TEXT, raw_json TEXT)')
    c.execute('CREATE TABLE sleep (calendar_date TEXT, average_hr_sleep REAL, raw_json TEXT, '
              'sleep_score_overall INTEGER)')
    c.execute('CREATE TABLE heart_rate (calendar_date TEXT, resting_hr INTEGER)')
    c.execute('CREATE TABLE training_status (calendar_date TEXT PRIMARY KEY, status TEXT, '
              'acute_load REAL, chronic_load REAL, raw_json TEXT)')


@pytest.fixture
def conn():
    c = sqlite3.connect(':memory:')
    _schema(c)
    yield c
    c.close()


def _night(c, day, hrv=None, sleep_hr=None, raw_hr=None, resting=None, score=None):
    if hrv is not None:
        raw = json.dumps({'baseline': {'lowUpper': 37, 'balancedLow': 40, 'balancedUpper': 56}})
        c.execute('INSERT INTO hrv VALUES (?,?,?,?,?,?,?)', (day, hrv, hrv + 1, 37, 56, 'BALANCED', raw))
    if sleep_hr is not None or raw_hr is not None or score is not None:
        raw = json.dumps({'dailySleepDTO': {'avgHeartRate': raw_hr}})
        c.execute('INSERT INTO sleep VALUES (?,?,?,?)', (day, sleep_hr, raw, score))
    if resting is not None:
        c.execute('INSERT INTO heart_rate VALUES (?,?)', (day, resting))


def test_every_night_is_listed_oldest_first_with_gaps_as_none(conn):
    _night(conn, '2026-10-23', hrv=42, sleep_hr=55.4, resting=48)
    _night(conn, '2026-10-25', hrv=38, sleep_hr=58.0, resting=50)
    nights = recovery_trends.recovery_trends(conn, TODAY, days=3)['nights']
    assert [n['date'] for n in nights] == ['2026-10-23', '2026-10-24', '2026-10-25']
    assert nights[0]['hrv'] == 42 and nights[0]['hrv_7d'] == 43
    # Garmin's balanced range, not the 'low' threshold stored in baseline_low
    assert (nights[0]['hrv_baseline_low'], nights[0]['hrv_baseline_high']) == (40, 56)
    assert nights[1]['hrv'] is None and nights[1]['sleep_hr'] is None and nights[1]['resting_hr'] is None
    assert nights[2]['sleep_hr'] == 58.0 and nights[2]['resting_hr'] == 50


def test_overnight_hr_falls_back_to_the_raw_sleep_json(conn):
    _night(conn, '2026-10-24', raw_hr=57)                 # older sync: column empty
    _night(conn, '2026-10-25', sleep_hr=55.7, raw_hr=56)  # the column wins when it's there
    nights = recovery_trends.recovery_trends(conn, TODAY, days=2)['nights']
    assert [n['sleep_hr'] for n in nights] == [57, 55.7]


def test_rolling_averages_need_four_of_seven_nights(conn):
    for day, hr in [('2026-10-19', 50), ('2026-10-20', 52), ('2026-10-21', 54)]:
        _night(conn, day, sleep_hr=hr, resting=hr - 4)
    nights = recovery_trends.recovery_trends(conn, TODAY, days=7)['nights']
    assert nights[2]['sleep_hr_7d'] is None               # only 3 nights so far
    _night(conn, '2026-10-22', sleep_hr=56, resting=52)
    nights = recovery_trends.recovery_trends(conn, TODAY, days=7)['nights']
    assert nights[3]['sleep_hr_7d'] == 53.0 and nights[3]['resting_hr_7d'] == 49.0
    assert nights[6]['sleep_hr_7d'] == 53.0               # gaps don't count as zero


def test_sleep_score_has_its_own_rolling_average(conn):
    for day, score in [('2026-10-22', 60), ('2026-10-23', 70), ('2026-10-24', 80), ('2026-10-25', 90)]:
        _night(conn, day, score=score)
    [night] = recovery_trends.recovery_trends(conn, TODAY, days=1)['nights']
    assert night['sleep_score'] == 90 and night['sleep_score_7d'] == 75.0
    assert night['sleep_hr'] is None


def test_the_first_nights_average_in_the_week_before_the_range(conn):
    for day in ['2026-10-19', '2026-10-20', '2026-10-21', '2026-10-22']:
        _night(conn, day, sleep_hr=54)
    [night] = recovery_trends.recovery_trends(conn, TODAY, days=1)['nights']
    assert night['date'] == '2026-10-25' and night['sleep_hr_7d'] == 54.0


def test_weeks_run_monday_to_sunday_and_average_the_nights_they_have(conn):
    _night(conn, '2026-10-18', hrv=30)                    # Sunday: last week
    _night(conn, '2026-10-19', hrv=40, sleep_hr=54, score=80)   # Monday: this week
    _night(conn, '2026-10-21', hrv=44, sleep_hr=56, score=71)
    weeks = recovery_trends.recovery_trends(conn, TODAY, days=8)['weeks']
    assert weeks == [
        {'start': '2026-10-12', 'hrv': 30.0, 'sleep_hr': None, 'resting_hr': None, 'sleep_score': None,
         'acute_load': None, 'chronic_load': None, 'nights': 1},
        {'start': '2026-10-19', 'hrv': 42.0, 'sleep_hr': 55.0, 'resting_hr': None, 'sleep_score': 75.5,
         'acute_load': None, 'chronic_load': None, 'nights': 2},
    ]


def test_missing_tables_are_empty_not_an_error():
    c = sqlite3.connect(':memory:')
    data = recovery_trends.recovery_trends(c, TODAY, days=2)
    assert [n['hrv'] for n in data['nights']] == [None, None]
    c.close()


class _User:
    email = 'trends@example.com'


def test_coach_tool_returns_what_the_charts_read(tmp_path, monkeypatch):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    from paths import garmin_db_for
    path = garmin_db_for(_User.email)
    path.parent.mkdir(parents=True)
    c = sqlite3.connect(path)
    _schema(c)
    _night(c, date.today().isoformat(), hrv=41, sleep_hr=55, resting=49)
    c.commit()

    from mcp_handler import MCPHandler
    result = MCPHandler(_User(), None).execute_tool('recovery_trends', {'weeks': 500, 'nights': 'x'})

    assert len(result['weeks']) == 26 and len(result['nights']) == 14   # bad input falls back to defaults
    full = recovery_trends.recovery_trends(c, date.today(), days=26 * 7)
    assert result['nights'] == full['nights'][-14:]
    assert result['weeks'] == full['weeks'][-26:]
    assert result['nights'][-1]['hrv'] == 41
    c.close()


def _load(c, day, acute, chronic, status='PRODUCTIVE_3', low=None, high=None):
    dto = {'dailyTrainingLoadAcute': acute, 'dailyTrainingLoadChronic': chronic}
    if low is not None:
        dto.update(minTrainingLoadChronic=low, maxTrainingLoadChronic=high)
    raw = json.dumps({'latestTrainingStatusData': {'3453877450': {'acuteTrainingLoadDTO': dto}}})
    c.execute('INSERT INTO training_status VALUES (?,?,?,?,?)', (day, status, acute, chronic, raw))


def test_training_load_and_garmins_range_each_night(conn):
    _load(conn, '2026-10-23', 258, 376, status='RECOVERY_2', low=300.8, high=564)
    _load(conn, '2026-10-25', 420, 340, status='STRAINED_1')
    nights = recovery_trends.recovery_trends(conn, TODAY, days=3)['nights']
    assert {k: nights[0][k] for k in ('acute_load', 'chronic_load', 'load_low', 'load_high', 'load_status')} == {
        'acute_load': 258, 'chronic_load': 376, 'load_low': 300.8, 'load_high': 564, 'load_status': 'Recovery'}
    # A day Garmin has no status for is None, never 0
    assert nights[1]['acute_load'] is None and nights[1]['load_status'] is None
    # No range in the raw JSON: no band that day, loads still there
    assert (nights[2]['acute_load'], nights[2]['load_low'], nights[2]['load_status']) == (420, None, 'Strained')


def test_weekly_load_averages(conn):
    _load(conn, '2026-10-19', 200, 300)
    _load(conn, '2026-10-20', 300, 310)
    weeks = recovery_trends.recovery_trends(conn, TODAY, days=7)['weeks']
    assert (weeks[-1]['acute_load'], weeks[-1]['chronic_load']) == (250, 305)


def test_no_training_status_table_is_no_load(conn):
    conn.execute('DROP TABLE training_status')
    _night(conn, '2026-10-25', hrv=38)
    night = recovery_trends.recovery_trends(conn, TODAY, days=1)['nights'][0]
    assert night['hrv'] == 38 and night['acute_load'] is None
