"""
Tests for body_metrics — weight, body composition and blood pressure readings with monthly and yearly averages.
"""
import sqlite3
from datetime import date, datetime, timezone

import pytest

import body_metrics

TODAY = date(2026, 10, 31)


@pytest.fixture
def conn():
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE weight (timestamp INTEGER PRIMARY KEY, calendar_date TEXT, weight REAL, '
              'body_fat REAL, body_water REAL, bone_mass REAL, muscle_mass REAL, source TEXT)')
    c.execute('CREATE TABLE blood_pressure (calendar_date TEXT PRIMARY KEY, systolic REAL, '
              'diastolic REAL, pulse REAL)')
    yield c
    c.close()


def _weigh(c, day, grams, fat=None, muscle=None, source='INDEX_SCALE'):
    ts = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp() * 1000)
    c.execute('INSERT INTO weight VALUES (?,?,?,?,?,?,?,?)',
              (ts, day, grams, fat, None, None, muscle, source))


def test_weights_in_kg_newest_first(conn):
    _weigh(conn, '2026-08-29', 84589, fat=17.7, muscle=66110)
    _weigh(conn, '2026-10-25', 86220)
    readings = body_metrics.body_metrics(conn, TODAY)['weight']['readings']
    assert [(r['date'], r['kg'], r['body_fat_pct'], r['muscle_kg']) for r in readings] == [
        ('2026-10-25', 86.2, None, None),
        ('2026-08-29', 84.6, 17.7, 66.1),
    ]


def test_profile_weight_is_not_a_weigh_in(conn):
    _weigh(conn, '2025-08-18', 67000, source='USER_SETTING')
    _weigh(conn, '2025-08-20', 81000, source='MANUAL')
    data = body_metrics.body_metrics(conn, TODAY)['weight']
    assert [r['kg'] for r in data['readings']] == [81.0]
    assert data['yearly'] == [{'period': '2025', 'readings': 1, 'kg': 81.0,
                               'body_fat_pct': None, 'muscle_kg': None}]


def test_monthly_covers_recent_months_yearly_everything(conn):
    _weigh(conn, '2012-09-22', 86700, fat=17.7)
    _weigh(conn, '2025-11-05', 81230, fat=15.5)
    _weigh(conn, '2026-10-01', 85000)
    _weigh(conn, '2026-10-25', 86000)
    data = body_metrics.body_metrics(conn, TODAY, months=12)['weight']
    assert [(m['period'], m['kg'], m['readings']) for m in data['monthly']] == [
        ('2025-11', 81.2, 1), ('2026-10', 85.5, 2)]
    assert [(y['period'], y['kg'], y['body_fat_pct']) for y in data['yearly']] == [
        ('2012', 86.7, 17.7), ('2025', 81.2, 15.5), ('2026', 85.5, None)]


def test_blood_pressure(conn):
    conn.execute("INSERT INTO blood_pressure VALUES ('2026-10-20', 131, 81, 55)")
    conn.execute("INSERT INTO blood_pressure VALUES ('2026-10-25', 122, 83, 51)")
    conn.execute("INSERT INTO blood_pressure VALUES ('2014-08-07', 120, 80, 50)")
    bp = body_metrics.body_metrics(conn, TODAY, readings=1)['blood_pressure']
    assert bp['readings'] == [{'date': '2026-10-25', 'systolic': 122, 'diastolic': 83, 'pulse': 51}]
    assert bp['monthly'] == [{'period': '2026-10', 'readings': 2, 'systolic': 126.5,
                              'diastolic': 82.0, 'pulse': 53.0}]
    assert [y['period'] for y in bp['yearly']] == ['2014', '2026']


def test_no_tables_is_empty_not_an_error():
    c = sqlite3.connect(':memory:')
    data = body_metrics.body_metrics(c, TODAY)
    assert data['weight'] == {'readings': [], 'monthly': [], 'yearly': []}
    assert data['blood_pressure'] == {'readings': [], 'monthly': [], 'yearly': []}


def test_weight_history_one_entry_per_day_oldest_first(conn):
    _weigh(conn, '2026-08-29', 84000, fat=17.7)
    # A second weigh-in that evening, with no body fat: not averaged in as 0
    conn.execute('INSERT INTO weight VALUES (?,?,?,?,?,?,?,?)',
                 (1788037200000, '2026-08-29', 85000, 0, None, None, None, 'INDEX_SCALE'))
    _weigh(conn, '2026-07-01', 83900)
    _weigh(conn, '2026-08-30', 67000, source='USER_SETTING')  # the profile weight, not a weigh-in
    data = body_metrics.weight_history(conn)
    assert data['weigh_ins'] == [
        {'date': '2026-07-01', 'kg': 83.9, 'body_fat_pct': None},
        {'date': '2026-08-29', 'kg': 84.5, 'body_fat_pct': 17.7},
    ]
    assert data['monthly'] == [{'month': '2026-07', 'kg': 83.9, 'readings': 1},
                               {'month': '2026-08', 'kg': 84.5, 'readings': 1}]
