"""Shoes by run type: what goes on which run, once, in the right account.
Garmin is a fake holding the gear on each activity."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import shoes
from database import Base
from models import (ActivityShoes, AthleteProfile, SyncJob, TrainingPlan, TrainingWorkout, User,
                    UserSettings)

BOSTON = '3ddb2daa-d094-4739-92c0-0c30315203cc'
RISE = '403d515e-1885-4be9-b193-fe6a52a1b1fa'
SL2 = '96454f05-78ab-49b7-bdfa-22dc0ece4d28'
NAMES = {BOSTON: 'Boston 3', RISE: 'Rise 2', SL2: 'SL2'}
SINCE = datetime(2026, 12, 1, 8, 0)
PAST, TEMPO, LONG, EASY, RACE = 1, 2, 3, 4, 5


class FakeGarmin:
    def __init__(self):
        self.gear = {}       # activity id -> [gear id]
        self.sessions = 0
        self.calls = []
        self.broken = set()  # activity ids Garmin fails on

    @contextmanager
    def session(self, settings, email):
        self.sessions += 1
        yield self

    def api_fetch(self, path):
        self.calls.append(path)
        if 'filterGear' in path:
            activity = int(path.split('=')[1])
            if activity in self.broken:
                return None
            # As Garmin does: no dashes here
            return [{'uuid': g.replace('-', ''), 'displayName': NAMES.get(g, 'Bike'),
                     'gearTypeName': 'Shoes' if g in NAMES else 'Bike'}
                    for g in self.gear.get(activity, [])]
        gear_id = path.split('/activities/')[1].split('/')[0]
        return [{'activityId': a} for a, worn in self.gear.items() if gear_id in worn]

    def gear_link(self, gear_id, activity_id, link=True):
        worn = self.gear.setdefault(int(activity_id), [])
        worn.append(gear_id) if link else worn.remove(gear_id)


@pytest.fixture
def garmin(monkeypatch):
    fake = FakeGarmin()
    monkeypatch.setattr(shoes, '_garmin', fake.session)
    return fake


@pytest.fixture
def db(monkeypatch, tmp_path):
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    s = Session()
    for uid in ('u1', 'u2'):
        s.add(User(id=uid, email=f'{uid}@example.com', name=uid))
        s.add(UserSettings(user_id=uid, garmin_email='x', garmin_data_dir='x',
                           garmin_password_encrypted='x'))
    s.add(AthleteProfile(user_id='u1', shoes_json={
        'speed': BOSTON, 'long': RISE, 'general': SL2, 'since': SINCE.isoformat(), 'filled': True}))
    s.add(TrainingPlan(id='p1', user_id='u1', name='Plan', status='active'))
    s.commit()
    _garmin_db('u1@example.com', [BOSTON, RISE, SL2])
    yield s
    s.close()


def _garmin_db(email, gear):
    path = shoes.garmin_db_for(email)
    path.parent.mkdir(parents=True)
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, start_time_gmt TEXT)")
    conn.execute("""CREATE TABLE gear (gear_id TEXT, gear_type TEXT, display_name TEXT, brand TEXT,
                    distance_used_meters REAL, max_usage_distance_meters REAL, status TEXT)""")
    conn.executemany("INSERT INTO gear VALUES (?, 'SHOES', ?, 'x', 46000, 1000000, 'ACTIVE')",
                     [(g, NAMES[g]) for g in gear])
    conn.execute("INSERT INTO gear VALUES ('6df57672-6f0d-4564-acae-646929ec0ffd','BIKE','Cube','x',1,1,'ACTIVE')")
    conn.commit()
    conn.close()


def _run(db, activity_id, kind=None, start=SINCE + timedelta(hours=4), sport='running'):
    conn = sqlite3.connect(str(shoes.garmin_db_for('u1@example.com')))
    conn.execute("INSERT INTO activity VALUES (?,?,?)",
                 (activity_id, sport, start.strftime('%Y-%m-%d %H:%M:%S')))
    conn.commit()
    conn.close()
    if kind:
        db.add(TrainingWorkout(plan_id='p1', week_number=1, day_of_week=1, workout_type=kind,
                               description='x', completed=True, actual_activity_id=str(activity_id)))
        db.commit()


def _sync(db, uid='u1'):
    shoes.sync_shoes(db, db.get(User, uid), db.query(UserSettings).filter_by(user_id=uid).one())


def _row(db, activity_id):
    db.expire_all()
    return db.query(ActivityShoes).filter_by(user_id='u1', activity_id=activity_id).first()


def test_each_run_type_gets_its_shoe_and_other_runs_are_left(db, garmin):
    _run(db, TEMPO, 'tempo'); _run(db, LONG, 'long'); _run(db, EASY, 'easy'); _run(db, RACE)
    _run(db, 9, sport='cycling')
    garmin.gear = {RACE: [RISE]}
    _sync(db)
    assert garmin.gear == {TEMPO: [BOSTON], LONG: [RISE], EASY: [SL2], RACE: [RISE]}
    assert _row(db, RACE).shoes == [{'id': RISE, 'name': 'Rise 2'}] and not _row(db, RACE).handled
    assert _row(db, 9) is None


def test_replaces_another_shoe_but_not_other_gear(db, garmin):
    bike = '6df57672-6f0d-4564-acae-646929ec0ffd'
    _run(db, TEMPO, 'intervals')
    garmin.gear = {TEMPO: [RISE, bike]}
    _sync(db)
    assert sorted(garmin.gear[TEMPO]) == sorted([BOSTON, bike])


def test_a_run_is_set_once_and_no_new_run_opens_no_session(db, garmin):
    _run(db, TEMPO, 'tempo')
    _sync(db)
    garmin.gear[TEMPO] = [RISE]  # changed in Garmin Connect afterwards
    _sync(db)
    assert garmin.gear[TEMPO] == [RISE]
    assert garmin.sessions == 1


def test_a_failure_is_retried_and_does_not_stop_the_others(db, garmin):
    _run(db, TEMPO, 'tempo'); _run(db, EASY, 'easy')
    garmin.broken = {TEMPO}
    _sync(db)
    assert _row(db, TEMPO) is None and garmin.gear[EASY] == [SL2]
    garmin.broken = set()
    _sync(db)
    assert garmin.gear[TEMPO] == [BOSTON] and _row(db, TEMPO).handled


def test_no_shoe_for_a_type_leaves_the_run_and_a_later_choice_does_not_reach_back(db, garmin):
    profile = db.query(AthleteProfile).one()
    profile.shoes_json = {**profile.shoes_json, 'long': None}
    _run(db, LONG, 'long')
    garmin.gear = {LONG: [SL2]}
    _sync(db)
    profile.shoes_json = {**profile.shoes_json, 'long': RISE}
    db.commit()
    _sync(db)
    assert garmin.gear[LONG] == [SL2]


def test_first_fill_reads_60_days_by_shoe_and_changes_nothing(db, garmin):
    profile = db.query(AthleteProfile).one()
    profile.shoes_json = {**profile.shoes_json, 'filled': False}
    _run(db, PAST, 'tempo', start=SINCE - timedelta(days=10))
    _run(db, 7, start=SINCE - timedelta(days=61))
    garmin.gear = {PAST: [RISE], 7: [RISE]}
    _sync(db)
    assert garmin.gear == {PAST: [RISE], 7: [RISE]}
    assert _row(db, PAST).shoes[0]['name'] == 'Rise 2' and _row(db, 7) is None
    assert len(garmin.calls) == 3  # one per shoe
    _sync(db)
    assert garmin.sessions == 1


def test_does_nothing_without_shoes_in_settings(db, garmin):
    _sync(db, 'u2')
    assert garmin.sessions == 0


def test_correction_sticks_and_is_refused_during_a_sync(db, garmin):
    _run(db, TEMPO, 'tempo')
    _sync(db)
    user, settings = db.get(User, 'u1'), db.query(UserSettings).filter_by(user_id='u1').one()
    assert shoes.correct(db, user, settings, TEMPO, RISE) == {'id': RISE, 'name': 'Rise 2'}
    _sync(db)
    assert garmin.gear[TEMPO] == [RISE]
    assert shoes.correct(db, user, settings, TEMPO, None) == {'id': None, 'name': None}

    db.add(SyncJob(user_id='u1', status='running', started_at=datetime.utcnow()))
    db.commit()
    with pytest.raises(shoes.SyncRunning):
        shoes.correct(db, user, settings, TEMPO, BOSTON)
    assert garmin.gear[TEMPO] == []


def test_another_athletes_run_or_shoe_is_refused(db, garmin):
    _run(db, TEMPO, 'tempo')
    _sync(db)
    other, settings = db.get(User, 'u2'), db.query(UserSettings).filter_by(user_id='u2').one()
    with pytest.raises(LookupError):
        shoes.correct(db, other, settings, TEMPO, BOSTON)
    with pytest.raises(ValueError):
        shoes.clean_choices('u2@example.com', {'speed': BOSTON}, None)


def test_choices_keep_the_first_save_date_and_shoes_list_leaves_out_bikes(db):
    again = shoes.clean_choices('u1@example.com', {'speed': RISE}, db.query(AthleteProfile).one().shoes_json)
    assert again == {'speed': RISE, 'long': None, 'general': None, 'since': SINCE.isoformat(), 'filled': True}
    assert [s['name'] for s in shoes.available('u1@example.com')] == ['Boston 3', 'Rise 2', 'SL2']
