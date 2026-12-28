"""Which planned workout an activity report judges the activity against."""
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import activity_extractor
from activity_extractor import get_coaching_context
from database import Base
from models import TrainingPlan, TrainingWorkout, User


def _workout(plan_id, week, day, kind, **kw):
    return TrainingWorkout(plan_id=plan_id, week_number=week, day_of_week=day,
                           workout_type=kind, description=kind, **kw)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(activity_extractor, 'SessionLocal', Session)
    s = Session()
    for uid in ('u1', 'u2'):
        s.add(User(id=uid, email=f'{uid}@example.com', name=uid))
    # Monday 2 Nov 2026, two weeks
    s.add(TrainingPlan(id='p1', user_id='u1', name='p1', status='active', total_weeks=2,
                       start_date=datetime(2026, 11, 2), end_date=datetime(2026, 11, 15)))
    s.add_all([_workout('p1', 1, 0, 'rest'), _workout('p1', 1, 1, 'tempo'),
               _workout('p1', 2, 1, 'intervals'), _workout('p1', 2, 6, 'long')])
    s.commit()
    yield s
    s.close()


def _planned(user_id, activity_id, date):
    intent = get_coaching_context(user_id, activity_id, date)['activity_intent']
    return intent['planned_workout']['type'] if intent['source'] == 'training_plan' else None


@pytest.mark.parametrize('date, kind', [
    ('2026-11-03', 'tempo'), ('2026-11-10', 'intervals'), ('2026-11-15', 'long')])
def test_the_session_planned_that_day(db, date, kind):
    assert _planned('u1', 1, date) == kind


def test_a_day_with_nothing_planned_is_ad_hoc(db):
    assert _planned('u1', 1, '2026-11-05') is None


def test_the_matched_session_wins_over_the_days(db):
    """The long run done on the Tuesday"""
    db.query(TrainingWorkout).filter_by(workout_type='long').one().actual_activity_id = '7'
    db.commit()
    assert _planned('u1', 7, '2026-11-10') == 'long'


def test_a_second_activity_that_day_is_ad_hoc(db):
    """The evening walk after the tempo run"""
    db.query(TrainingWorkout).filter_by(workout_type='tempo').one().actual_activity_id = '5'
    db.commit()
    assert _planned('u1', 5, '2026-11-03') == 'tempo'
    assert _planned('u1', 6, '2026-11-03') is None


def test_a_match_in_a_replaced_plan_still_counts(db):
    db.add(TrainingPlan(id='old', user_id='u1', name='old', status='replaced', total_weeks=1,
                        start_date=datetime(2026, 10, 5), end_date=datetime(2026, 10, 11)))
    db.add(_workout('old', 1, 2, 'easy', actual_activity_id='9'))
    db.commit()
    assert _planned('u1', 9, '2026-10-07') == 'easy'


def test_never_another_athletes_plan(db):
    db.query(TrainingWorkout).filter_by(workout_type='long').one().actual_activity_id = '7'
    db.commit()
    assert _planned('u2', 7, '2026-11-15') is None
