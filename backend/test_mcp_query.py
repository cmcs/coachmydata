"""garmin_query keeps its results small enough to replay every chat turn"""
import pytest
def test_garmin_query_leaves_out_raw_json_and_caps_rows():
    from mcp_handler import _query_result, QUERY_MAX_ROWS
    big = '{"sleepLevels": [' + '1,' * 5000 + '1]}'
    result = _query_result(['calendar_date', 'raw_json'], [('2026-11-01', big)])
    assert result['rows'][0]['calendar_date'] == '2026-11-01'
    assert 'omitted' in result['rows'][0]['raw_json'] and len(result['rows'][0]['raw_json']) < 200
    many = _query_result(['n'], [(i,) for i in range(QUERY_MAX_ROWS + 1)])
    assert many['count'] == QUERY_MAX_ROWS and 'truncated' in many


def test_garmin_query_is_read_only(tmp_path):
    import sqlite3
    from types import SimpleNamespace
    from mcp_handler import MCPHandler
    db = tmp_path / 'garmin.db'
    sqlite3.connect(db).execute('CREATE TABLE sleep (calendar_date TEXT)')
    handler = object.__new__(MCPHandler)
    handler.db_path = db
    with pytest.raises(sqlite3.OperationalError, match='readonly'):
        handler.execute_tool('garmin_query', {'sql': 'DROP TABLE sleep'})
    assert sqlite3.connect(db).execute('SELECT count(*) FROM sleep').fetchone() == (0,)


def test_garmin_query_cant_attach_another_database(tmp_path):
    import sqlite3
    from mcp_handler import MCPHandler
    db = tmp_path / 'garmin.db'
    other = tmp_path / 'other.db'
    sqlite3.connect(db).execute('CREATE TABLE sleep (calendar_date TEXT)')
    sqlite3.connect(other).execute('CREATE TABLE secret (x TEXT)')
    handler = object.__new__(MCPHandler)
    handler.db_path = db
    with pytest.raises(sqlite3.DatabaseError, match='not authorized'):
        handler.execute_tool('garmin_query', {'sql': f"ATTACH DATABASE '{other}' AS other"})
    # Ordinary reads still work
    assert handler.execute_tool('garmin_query', {'sql': 'SELECT count(*) AS n FROM sleep'})['rows'] == [{'n': 0}]
