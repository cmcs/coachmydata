"""A strength activity's coaching report is about its sets, not running measures"""
import json
from datetime import date
from types import SimpleNamespace

import pytest

import activity_extractor
import strength
from coaching_analysis_prompt import build_strength_prompt
from models import TrainingWorkout
from test_activity_intent import db  # noqa: F401 (a two-week plan from Mon 2 Nov 2026)
from test_strength import REST, _session, conn  # noqa: F401

DEADLIFT = ('DEADLIFT', 'TRAP_BAR_DEADLIFT')
SUMMARY = {'name': 'Deadlifts', 'type': 'strength_training', 'date': '2026-11-04', 'start_time': '17:04',
           'duration_minutes': 4.0, 'average_hr': 65, 'max_hr': 95}


@pytest.fixture
def lifts(conn):  # noqa: F811
    _session(conn, 1, '2026-10-20', [(*DEADLIFT, 5, 40000, 20)])
    _session(conn, 2, '2026-11-04', [(*DEADLIFT, 5, 50000, 2), REST, (*DEADLIFT, 5, 50000, 21)])
    _session(conn, 3, '2026-11-10', [(*DEADLIFT, 5, 60000, 20)])
    _session(conn, 4, '2026-11-04', [], atype='running')
    return conn


def _prompt(session, planned=()):
    return build_strength_prompt({'summary': SUMMARY}, {'athlete': {'age': 51}, 'goals': 'Cork Marathon'},
                                 session, list(planned))


def test_its_sets_and_only_what_came_before(lifts):
    s = strength.activity_session(lifts, 2)
    assert [x['kg'] for x in s['exercises'][0]['sets']] == [50.0, 50.0]
    assert [x['date'] for x in s['earlier']] == ['2026-10-20'] and s['same_day'] == []


def test_a_run_is_not_a_strength_session(lifts):
    assert strength.activity_session(lifts, 4) is None


def test_the_prompt_has_the_sets_and_no_running_measures(lifts):
    text = _prompt(strength.activity_session(lifts, 2),
                   [{'date': '2026-11-03', 'type': 'tempo', 'description': 'Tempo', 'distance_km': 8.0, 'status': 'done'}])
    assert 'Trap-bar Deadlift: 5 reps x 50 kg; 5 reps x 50 kg' in text
    assert '2026-10-20:\n  Trap-bar Deadlift: 5 reps x 40 kg' in text and '60 kg' not in text
    assert '2026-11-03: tempo, Tempo, 8 km (done)' in text and 'Cork Marathon' in text
    for word in ('ad-hoc run', 'Pace', 'Cadence', '"pacing"', '"dynamics"'):
        assert word not in text


def test_unidentified_sets_are_said_to_be_unknown(conn):  # noqa: F811
    _session(conn, 1, '2026-11-04', [('UNKNOWN', None, 8, None, 30)])
    text = _prompt(strength.activity_session(conn, 1))
    assert 'None the watch could identify' in text and 'None recorded.' in text and 'None planned.' in text


def test_ticked_sets_the_same_day_are_kept_apart(lifts, monkeypatch):
    import strength_log
    pull = {'name': 'Pull-up', 'source': 'ticked', 'note': 'Dead hang', 'sets': [{'reps': None, 'kg': None, 'seconds': 15}]}
    monkeypatch.setattr(strength_log, 'app_sessions', lambda *a, **kw: [
        {'date': '2026-11-04', 'source': 'ticked', 'minutes': 9, 'exercises': [pull]}])
    text = _prompt(strength.activity_session(lifts, 2, user_id='u1'))
    assert 'Other strength work the same day:\n  Pull-up: 15 s (Dead hang)' in text


def test_plan_sessions_two_days_either_side(db):  # noqa: F811
    db.query(TrainingWorkout).filter_by(workout_type='tempo').one().completed = True
    db.commit()
    around = activity_extractor.planned_around
    assert [(w['date'], w['type'], w['status']) for w in around('u1', date(2026, 11, 4))] == [('2026-11-03', 'tempo', 'done')]
    assert around('u1', date(2026, 11, 6)) == []
    assert around('u2', date(2026, 11, 4)) == []


@pytest.mark.parametrize('activity_id, strong', [(2, True), (4, False)])
def test_the_report_tool_picks_the_prompt(lifts, db, monkeypatch, tmp_path, activity_id, strong):  # noqa: F811
    import sqlite3
    import activity_detail
    import coaching_analysis_prompt
    import database
    import llm_client
    import mcp_handler
    path = tmp_path / 'garmin.db'
    lifts.commit()
    with sqlite3.connect(path) as copy:
        lifts.backup(copy)
    monkeypatch.setattr(mcp_handler, 'garmin_db_for', lambda email: path)
    monkeypatch.setattr(database, 'SessionLocal', activity_extractor.SessionLocal)
    kind = 'strength_training' if strong else 'running'
    monkeypatch.setattr(activity_extractor, 'extract_activity_data',
                        lambda *a: {'summary': {**SUMMARY, 'type': kind}, 'weather': None})
    monkeypatch.setattr(activity_detail, 'activity_detail', lambda *a: None)
    monkeypatch.setattr(coaching_analysis_prompt, 'build_coaching_prompt', lambda *a, **kw: 'THE RUN PROMPT')
    asked = {}

    class LLM:
        model_id = 'm'

        def converse_with_tool_handler(self, messages, system_prompt, **kw):
            asked.update(text=messages[0]['content'][0]['text'], system=system_prompt)
            return {'content': [{'text': json.dumps({'summary': 'ok'})}]}

    monkeypatch.setattr(llm_client, 'get_llm_client', LLM)
    handler = mcp_handler.MCPHandler(SimpleNamespace(id='u1', email='u1@example.com'), None)
    report = handler.execute_tool('activity_coaching_report', {'activity_id': activity_id})
    assert report['summary'] == 'ok' and report['weather_source'] is None
    if strong:
        assert '5 reps x 50 kg' in asked['text'] and 'running and strength coach' in asked['system']
    else:
        assert asked['text'] == 'THE RUN PROMPT' and 'elite running coach' in asked['system']
