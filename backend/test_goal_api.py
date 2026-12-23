"""
Tests for goal_api.py's delete_goal — specifically the cascade-delete fix.

Production bug: deleting a goal was blocked outright whenever it had any
associated TrainingPlan, regardless of status (active, replaced, or
cancelled), and there was no endpoint to delete a plan directly either — so
an abandoned goal with a cancelled plan could never be removed. Fixed by
cascading the delete (goal -> its plans -> those plans' workouts) instead
of refusing.
"""
from datetime import datetime

import pytest
from flask import Flask
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import goal_api
from models import Goal, TrainingPlan, TrainingWorkout


class _FakeUser:
    def __init__(self, id):
        self.id = id


@pytest.fixture
def db_session(monkeypatch):
    """In-memory SQLite bound to the app's real models, with goal_api's
    module-level SessionLocal patched to hand out this same session —
    goal_api.py calls SessionLocal() internally rather than taking one as
    an argument, so tests have to intercept it there."""
    from database import Base
    import models  # noqa: F401 — registers model classes on Base.metadata

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr(goal_api, 'SessionLocal', lambda: session)
    yield session
    session.close()


@pytest.fixture
def app_context():
    # delete_goal calls jsonify(), which needs an active Flask app context.
    app = Flask(__name__)
    with app.app_context():
        yield


def _call(user, goal_id):
    """delete_goal returns a bare jsonify() Response on success but a
    (Response, status) tuple on the error paths — normalize both to
    (response, status_code)."""
    result = goal_api.delete_goal(user, goal_id)
    if isinstance(result, tuple):
        return result
    return result, result.status_code


class TestDeleteGoalCascades:
    def test_deletes_goal_with_no_plans(self, db_session, app_context):
        goal = Goal(id='g1', user_id='u1', name='Sub 21 5k', race_distance='5k', race_date=datetime.now())
        db_session.add(goal)
        db_session.commit()

        response, status = _call(_FakeUser('u1'), 'g1')

        assert status == 200
        assert response.json['success'] is True
        assert response.json['deleted_plans'] == 0
        assert db_session.query(Goal).filter(Goal.id == 'g1').first() is None

    def test_deletes_goal_with_a_cancelled_plan_and_its_workouts(self, db_session, app_context):
        """The actual reported bug: a goal with an abandoned/cancelled plan
        couldn't be deleted at all before this fix — 'Cannot delete goal
        with 1 associated training plan(s)' with no way to remove the plan
        either."""
        goal = Goal(id='g1', user_id='u1', name='Sub 21 5k', race_distance='5k', race_date=datetime.now())
        plan = TrainingPlan(id='p1', user_id='u1', goal_id='g1', name='5K Plan', start_date=datetime.now(),
                             total_weeks=8, status='cancelled')
        workout = TrainingWorkout(id='w1', plan_id='p1', week_number=1, day_of_week=1,
                                   workout_type='easy', description='easy day', distance_km=5.0)
        db_session.add_all([goal, plan, workout])
        db_session.commit()

        response, status = _call(_FakeUser('u1'), 'g1')

        assert status == 200
        assert response.json['deleted_plans'] == 1
        assert db_session.query(Goal).filter(Goal.id == 'g1').first() is None
        assert db_session.query(TrainingPlan).filter(TrainingPlan.id == 'p1').first() is None
        assert db_session.query(TrainingWorkout).filter(TrainingWorkout.id == 'w1').first() is None

    def test_deletes_multiple_plans_for_one_goal(self, db_session, app_context):
        goal = Goal(id='g1', user_id='u1', name='Sub 21 5k', race_distance='5k', race_date=datetime.now())
        old_plan = TrainingPlan(id='p1', user_id='u1', goal_id='g1', name='Old Plan', start_date=datetime.now(),
                                 total_weeks=8, status='replaced')
        new_plan = TrainingPlan(id='p2', user_id='u1', goal_id='g1', name='New Plan', start_date=datetime.now(),
                                 total_weeks=8, status='active')
        db_session.add_all([goal, old_plan, new_plan])
        db_session.commit()

        response, status = _call(_FakeUser('u1'), 'g1')

        assert status == 200
        assert response.json['deleted_plans'] == 2
        assert db_session.query(TrainingPlan).filter(TrainingPlan.goal_id == 'g1').count() == 0

    def test_returns_404_for_missing_goal(self, db_session, app_context):
        response, status = _call(_FakeUser('u1'), 'does-not-exist')
        assert status == 404

    def test_does_not_delete_another_users_goal(self, db_session, app_context):
        goal = Goal(id='g1', user_id='owner', name='Sub 21 5k', race_distance='5k', race_date=datetime.now())
        db_session.add(goal)
        db_session.commit()

        response, status = _call(_FakeUser('someone-else'), 'g1')

        assert status == 404
        assert db_session.query(Goal).filter(Goal.id == 'g1').first() is not None


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
