"""get_current_week_workouts says when today is outside the plan instead of
showing week 1 or the last week as if it were this one"""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, TrainingPlan, TrainingWorkout, User


@pytest.fixture
def handler(monkeypatch):
    import plan_handler
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(plan_handler, 'SessionLocal', Session)
    db = Session()
    db.add(User(id='u1', email='a@example.com'))
    db.commit()

    def with_plan(start, weeks=4):
        db.add(TrainingPlan(id='p1', user_id='u1', name='Plan', status='active',
                            start_date=start, total_weeks=weeks))
        for week in range(1, weeks + 1):
            for day in range(7):
                db.add(TrainingWorkout(plan_id='p1', week_number=week, day_of_week=day,
                                       workout_type='easy', description=f'w{week}d{day}'))
        db.commit()
        return plan_handler.PlanToolHandler(SimpleNamespace(id='u1'), None)
    yield with_plan
    db.close()


def _monday(d):
    return d - timedelta(days=d.weekday())


def test_this_week_of_a_running_plan(handler):
    today = datetime.now()
    out = handler(_monday(today) - timedelta(weeks=1)).execute_tool('get_current_week_workouts', {})
    assert out['current_week'] == 2
    assert [w['is_today'] for w in out['workouts']].count(True) == 1


def test_after_the_plan_ended(handler):
    start = _monday(datetime.now()) - timedelta(weeks=6)
    out = handler(start, weeks=4).execute_tool('get_current_week_workouts', {})
    end = (start + timedelta(weeks=4, days=-1)).date()
    assert out['workouts'] == [] and 'current_week' not in out
    assert out['message'] == f"The plan ended on {end}: nothing is planned this week."


def test_before_the_plan_starts(handler):
    start = _monday(datetime.now()) + timedelta(weeks=2)
    out = handler(start).execute_tool('get_current_week_workouts', {})
    assert out['workouts'] == []
    assert out['message'] == f"The plan starts on {start.date()}: nothing is planned this week."
