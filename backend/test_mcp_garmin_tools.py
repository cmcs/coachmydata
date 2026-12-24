"""garmin_schema, the race prediction history, and Garmin's thresholds in athlete_profile"""
import json
import sqlite3

import mcp_handler
from mcp_handler import MCPHandler


def _handler(path):
    handler = object.__new__(MCPHandler)
    handler.db_path = path
    return handler


def test_schema_lists_tables_then_columns(tmp_path):
    db = tmp_path / 'garmin.db'
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE activity (activity_id INTEGER, distance_meters REAL)')
    conn.execute('CREATE TABLE goals (id INTEGER)')
    conn.execute('INSERT INTO activity VALUES (1, 5000)')
    conn.commit()
    conn.close()
    handler = _handler(db)
    index = handler.execute_tool('garmin_schema', {})
    assert index['tables'] == {'activity': 1} and index['empty_tables'] == ['goals']
    assert handler.execute_tool('garmin_schema', {'tables': 'activity, goals'})['tables'] == {
        'activity': ['activity_id', 'distance_meters'], 'goals': ['id']}
    wrong = handler.execute_tool('garmin_schema', {'tables': 'activities'})
    assert 'activities' in wrong['error'] and wrong['available'] == ['activity', 'goals']


def test_race_prediction_history_is_the_last_of_each_week(tmp_path):
    db = tmp_path / 'garmin.db'
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE race_predictions (calendar_date TEXT, time_5k REAL, time_10k REAL,'
                 ' time_half_marathon REAL, time_marathon REAL)')
    conn.executemany('INSERT INTO race_predictions VALUES (?,?,?,?,?)', [
        ('2026-11-15', 1420, 2950, 6600, None),   # Sunday, two weeks back
        ('2026-11-16', 1415, 2940, 6590, None),   # Monday
        ('2026-11-22', 1410, 2930, 6580, None),   # Sunday, same week
        ('2026-11-24', 1400, 2900, 6500, None),   # Tuesday, latest
    ])
    conn.commit()
    conn.close()
    handler = _handler(db)
    result = handler.execute_tool('garmin_race_predictions', {'weeks': 2})
    assert result['as_of'] == '2026-11-24'
    assert result['predictions']['5K'] == {'time': '23:20', 'seconds': 1400}
    assert [(h['date'], h['5K']) for h in result['history']] == [
        ('2026-11-22', '23:30'), ('2026-11-24', '23:20')]
    assert result['history'][-1]['Half Marathon'] == '1:48:20'
    assert len(handler.execute_tool('garmin_race_predictions', {})['history']) == 3


def test_garmin_physiology_takes_the_newest_threshold_and_zones(tmp_path):
    db = tmp_path / 'garmin.db'
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE lactate_threshold (calendar_date TEXT, heart_rate INTEGER,'
                 ' heart_rate_cycling INTEGER, heart_rate_rowing INTEGER)')
    conn.executemany('INSERT INTO lactate_threshold VALUES (?,?,?,?)', [
        ('2026-01-10', 150, None, None), ('2026-02-10', 155, None, None), ('2026-02-20', None, None, None)])
    conn.execute('CREATE TABLE hr_zones (id INTEGER PRIMARY KEY, raw_json TEXT)')
    conn.executemany('INSERT INTO hr_zones (raw_json) VALUES (?)', [
        (json.dumps({'sport': 'RUNNING', 'maxHeartRateUsed': 200, 'trainingMethod': 'HR_MAX',
                     **{f'zone{i}Floor': f for i, f in enumerate((100, 120, 140, 160, 180), 1)}}),),
        ('not json',)])
    conn.commit()
    conn.close()
    assert _handler(db)._garmin_physiology() == {'garmin': {
        'lactate_threshold_hr': {'running': {'bpm': 155, 'as_of': '2026-02-10'}},
        'hr_zones': {'running': {'zone_floors_bpm': [100, 120, 140, 160, 180],
                                 'max_hr': 200, 'method': 'HR_MAX'}}}}


def test_garmin_physiology_without_garmin_data(tmp_path):
    missing = tmp_path / 'garmin.db'
    assert _handler(missing)._garmin_physiology() == {}
    assert not missing.exists()  # looking never creates the file
    sqlite3.connect(missing).execute('CREATE TABLE sleep (x TEXT)')
    assert _handler(missing)._garmin_physiology() == {}
    assert mcp_handler.garmin_physiology(sqlite3.connect(missing)) == {}
