"""Ticked-off card exercises and sets told to the coach count as done sets
(strength_log.py), alongside the watch's (strength.sessions)"""
import sqlite3
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import optional_session as opt
import strength
import strength_log
from models import OptionalSession, StrengthLog, User

TODAY = date(2026, 11, 24)
USER = SimpleNamespace(id='u1', email='a@b.c')


@pytest.fixture
def db(monkeypatch):
    from database import Base
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    s = Session()
    s.add(User(id='u1', email='a@b.c', name='A'))
    s.commit()
    yield s
    s.close()


@pytest.fixture
def garmin(tmp_path, monkeypatch):
    path = tmp_path / 'garmin.db'
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, start_time_local TEXT,
                               duration_seconds REAL);
        CREATE TABLE activity_exercise_sets (activity_id INTEGER, set_number INTEGER,
            exercise_name TEXT, exercise_category TEXT, reps INTEGER, weight REAL,
            duration_seconds REAL, raw_json TEXT);
    """)
    c.commit()
    monkeypatch.setattr(opt, 'garmin_db_for', lambda email: path)
    yield c
    c.close()


PULL_HANG = {'name': 'Pull up', 'sets': 3, 'reps': None, 'seconds': 20, 'load_kg': None,
             'note': 'Dead hang'}
ROW = {'name': 'Inverted Row', 'sets': 2, 'reps': 8, 'seconds': None, 'load_kg': None}
PUSH = {'name': 'Push up', 'sets': 2, 'reps': 8, 'seconds': None, 'load_kg': None}


def _card(db, day, exercises, checked, status='suggested', sid=None):
    s = OptionalSession(id=sid or f'opt_{day}', user_id='u1', date=day, kind='strength',
                        title='Card', minutes=12, exercises=exercises, checked=checked, status=status)
    db.add(s)
    db.commit()
    return s


def _watch(garmin, aid, day, sets):
    garmin.execute("INSERT INTO activity VALUES (?, 'strength_training', ?, 900)", (aid, f'{day} 18:00:00'))
    for n, (name, category, reps) in enumerate(sets, 1):
        garmin.execute("INSERT INTO activity_exercise_sets VALUES (?, ?, ?, ?, ?, NULL, 60, '{}')",
                       (aid, n, name, category, reps))
    garmin.commit()


def _by_source(sessions):
    return [(s['date'], s['source'], [e['name'] for e in s['exercises']]) for s in sessions]


def test_only_ticked_exercises_count_at_the_prescription(db, garmin):
    _card(db, '2026-11-23', [PULL_HANG, ROW, PUSH], [0, 1])  # push-ups left unticked
    got = strength.sessions(garmin, days=30, today=TODAY, user_id='u1', db=db)
    assert _by_source(got) == [('2026-11-23', 'ticked', ['Pull up', 'Inverted Row'])]
    hang, row = got[0]['exercises']
    assert hang['sets'] == [{'reps': None, 'kg': None, 'seconds': 20}] * 3
    assert hang['note'] == 'Dead hang'
    assert row['sets'] == [{'reps': 8, 'kg': None, 'seconds': None}] * 2


def test_without_a_user_it_stays_watch_only(db, garmin):
    _card(db, '2026-11-23', [ROW], [0])
    assert strength.sessions(garmin, days=30, today=TODAY) == []


def test_a_tick_replaces_the_watch_for_that_exercise_only(db, garmin):
    # The watch logged the same push-ups as 0 reps, plus a plank that wasn't on the card
    _watch(garmin, 9, '2026-11-23', [('PUSH_UP', 'PUSH_UP', 0), ('', 'PLANK', None)])
    _card(db, '2026-11-23', [PUSH], [0])
    got = strength.sessions(garmin, days=30, today=TODAY, user_id='u1', db=db)
    assert _by_source(got) == [('2026-11-23', 'watch', ['Plank']),
                               ('2026-11-23', 'ticked', ['Push up'])]


def test_chat_log_round_trip(db, garmin):
    res = strength_log.log('u1', {'exercises': [
        {'name': 'push up', 'sets': [{'reps': 20}, {'reps': 20}]}]}, today=TODAY)
    assert res['success'] and res['date'] == '2026-11-24'
    entry = res['logged'][0]
    assert entry['exercise'] == 'Push-up'  # Garmin's catalog name
    assert entry['sets'] == [{'reps': 20, 'kg': None, 'seconds': None}] * 2

    got = strength.sessions(garmin, days=30, today=TODAY, user_id='u1', db=db)
    assert _by_source(got) == [('2026-11-24', 'chat', ['Push-up'])]
    assert got[0]['exercises'][0]['log_id'] == entry['id']

    assert strength_log.delete('u1', {'ids': [entry['id']]})['success']
    assert db.query(StrengthLog).count() == 0
    assert not strength_log.delete('u1', {'ids': [entry['id']]})['success']


def test_log_refuses_empty_sets_and_future_days(db):
    assert not strength_log.log('u1', {'exercises': [{'name': 'Push up', 'sets': [{}]}]}, today=TODAY)['success']
    assert not strength_log.log('u1', {'date': '2026-11-25', 'exercises': [
        {'name': 'Push up', 'sets': [{'reps': 5}]}]}, today=TODAY)['success']
    assert db.query(StrengthLog).count() == 0


def test_another_athletes_entries_cannot_be_deleted(db):
    db.add(User(id='u2', email='b@b.c', name='B'))
    db.add(StrengthLog(user_id='u2', date='2026-11-24', exercise='Push up', sets=[{'reps': 5}]))
    db.commit()
    other = db.query(StrengthLog).one().id
    assert not strength_log.delete('u1', {'ids': [other]})['success']
    assert db.query(StrengthLog).count() == 1


def test_card_last_time_shows_ticked_and_chat_with_date(db, garmin):
    _card(db, '2026-11-23', [ROW, PUSH], [0, 1], status='done', sid='yesterday')
    db.add(StrengthLog(user_id='u1', date='2026-11-24', exercise='Push up',
                       sets=[{'reps': 20, 'kg': None, 'seconds': None}]))
    db.commit()
    today = _card(db, '2026-11-25', [ROW, PUSH], None, sid='today')
    view = opt.to_dict(db, USER, today)
    row, push = view['exercises']
    assert row['last'] == {'sets': [{'reps': 8, 'kg': None, 'seconds': None}] * 2,
                           'date': '2026-11-23', 'source': 'ticked'}
    assert push['last']['source'] == 'chat' and push['last']['date'] == '2026-11-24'


def test_chat_logs_never_make_a_strength_day(db, garmin):
    db.add(StrengthLog(user_id='u1', date='2026-11-24', exercise='Push up', sets=[{'reps': 20}]))
    db.commit()
    assert opt.strength_done_between(db, garmin, 'u1', date(2026, 11, 23), TODAY) == 0


def test_coach_history_labels_each_source(db, garmin):
    _card(db, '2026-11-23', [ROW], [0])
    hist = strength.strength_history(garmin, days=30, today=TODAY, user_id='u1')
    ex = {e['name']: e for e in hist['exercises']}
    assert ex['Inverted Row']['last_source'] == 'ticked'
    assert 'ticked' in hist['note'] and 'chat' in hist['note']


def test_a_ticked_hang_under_a_pull_up_name_keeps_its_note(db, garmin):
    _card(db, '2026-11-23', [PULL_HANG], [0], status='done')
    ex = strength.strength_history(garmin, days=30, today=TODAY, user_id='u1')['exercises'][0]
    assert ex['name'] == 'Pull up' and ex['last_note'] == 'Dead hang'
    assert ex['best_set'] == {'reps': None, 'kg': None, 'seconds': 20, 'date': '2026-11-23',
                              'note': 'Dead hang'}
    today = _card(db, '2026-11-25', [PULL_HANG], None, sid='today')
    assert opt.to_dict(db, USER, today)['exercises'][0]['last']['note'] == 'Dead hang'
