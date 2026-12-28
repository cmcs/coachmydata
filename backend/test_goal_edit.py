"""Editing a goal (goal_edit.py), from the Goals screen and by the coach"""
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import goal_api
import plan_handler
from models import Base, Goal, TrainingPlan, User


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(goal_api, 'SessionLocal', Session)
    monkeypatch.setattr(plan_handler, 'SessionLocal', Session)
    s = Session()
    s.add_all([
        User(id='u1', email='a@example.com'), User(id='u2', email='b@example.com'),
        # Sunday 6 June 2027
        Goal(id='full', user_id='u1', name='June marathon', race_distance='marathon',
             race_date=datetime(2027, 6, 6), target_time_seconds=13500, notes='flat course'),
        Goal(id='half', user_id='u1', name='February half', race_distance='half',
             race_date=datetime(2027, 2, 7), target_time_seconds=6300),
        TrainingPlan(id='old', user_id='u1', goal_id='half', name='Old plan', status='replaced'),
        TrainingPlan(id='now', user_id='u1', goal_id='full', name='June plan', status='active',
                     race_date=datetime(2027, 6, 6), total_weeks=28)])
    s.commit()
    yield s
    s.close()


@pytest.fixture
def put(db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'get_current_user', lambda: SimpleNamespace(id='u1'))
    client = app_module.app.test_client()
    return lambda goal_id, **changes: client.put(f'/api/goals/{goal_id}', json=changes)


def _tool(user='u1', **params):
    return plan_handler.PlanToolHandler(SimpleNamespace(id=user), None).execute_tool('update_goal', params)


def test_the_form_saves_every_field(db, put):
    res = put('half', name='Spring 10k', race_distance='10k', race_date='2027-03-14T00:00:00.000Z',
              target_time_seconds=None, notes='hilly')
    assert res.status_code == 200 and res.json['plan_notice'] is None  # its plan was replaced
    goal = db.get(Goal, 'half')
    assert (goal.name, goal.race_distance, goal.race_date, goal.target_time_seconds, goal.notes) == (
        'Spring 10k', '10k', datetime(2027, 3, 14), None, 'hilly')


@pytest.mark.parametrize('changes, needs, old', [
    ({'target_time_seconds': 13200}, 'rebuild', 'target'),
    ({'race_date': '2027-06-05'}, 'rebuild', 'date'),  # the Saturday of the same week
    ({'race_date': '2027-06-07'}, 'new_plan', 'date'),  # the next day, but another week
    ({'race_distance': 'half'}, 'new_plan', 'distance'),
    ({'race_date': '2027-10-31', 'target_time_seconds': 13200}, 'new_plan', 'date and target'),
])
def test_the_plan_is_left_alone_and_what_it_needs_is_said(db, put, changes, needs, old):
    notice = put('full', **changes).json['plan_notice']
    assert notice['needs'] == needs
    assert notice['message'].startswith(f'Your training plan "June plan" still uses the old {old}. ')
    plan = db.get(TrainingPlan, 'now')
    assert (plan.status, plan.race_date, plan.total_weeks) == ('active', datetime(2027, 6, 6), 28)


def test_no_notice_when_nothing_the_plan_uses_changed(put):
    res = put('full', name='Cork', notes='new', race_distance='marathon',
              race_date='2027-06-06T00:00:00.000Z', target_time_seconds=13500)
    assert res.json['goal']['name'] == 'Cork' and res.json['plan_notice'] is None


def test_a_bad_date_changes_nothing(db, put):
    assert put('full', name='Changed', race_date='soon').status_code == 400
    assert db.get(Goal, 'full').name == 'June marathon'


def test_the_coach_changes_only_what_it_passes(db):
    out = _tool(goal_id='full', race_date='2027-06-13')
    assert out['success'] and out['goal']['race_date'] == '2027-06-13'
    assert out['plan_notice']['needs'] == 'new_plan'
    goal = db.get(Goal, 'full')
    assert (goal.name, goal.target_time_seconds, goal.notes) == ('June marathon', 13500, 'flat course')


def test_the_coach_can_remove_the_target_but_not_change_the_status(db):
    assert 'plan_notice' not in _tool(goal_id='half', target_time_seconds=0, status='cancelled')
    goal = db.get(Goal, 'half')
    assert goal.target_time_seconds is None and goal.status == 'active'


def test_another_athletes_goal_is_not_found(db, put, monkeypatch):
    import app as app_module
    assert _tool(user='u2', goal_id='full', name='x') == {'error': 'Goal not found'}
    monkeypatch.setattr(app_module, 'get_current_user', lambda: SimpleNamespace(id='u2'))
    assert put('full', name='x').status_code == 404
    assert db.get(Goal, 'full').name == 'June marathon'


def test_the_coach_has_the_tool_and_it_counts_as_a_change():
    from plan_tools import PLAN_TOOLS
    assert 'update_goal' in {t['toolSpec']['name'] for t in PLAN_TOOLS}
    assert 'update_goal' in plan_handler.MUTATING_TOOLS


def test_the_goal_the_active_plan_is_for_is_marked(db, put):
    import app as app_module
    goals = app_module.app.test_client().get('/api/goals').json['goals']
    # the half's plan was replaced, so only the marathon has one
    assert {g['id']: g['active_plan'] for g in goals} == {'full': 'June plan', 'half': None}


def test_the_goal_with_the_active_plan_is_listed_first_then_by_date(db, put):
    import app as app_module
    db.add(Goal(id='autumn', user_id='u1', name='Autumn marathon', race_distance='marathon',
                race_date=datetime(2027, 10, 31)))
    db.commit()
    order = lambda: [g['id'] for g in app_module.app.test_client().get('/api/goals').json['goals']]
    assert order() == ['full', 'half', 'autumn']
    db.get(TrainingPlan, 'now').status = 'replaced'
    db.commit()
    assert order() == ['half', 'full', 'autumn']


@pytest.mark.parametrize('status', ['achieved', 'missed', 'cancelled'])
def test_a_goal_no_longer_active_ends_its_plan_and_reopening_brings_it_back(db, put, status):
    assert put('full', status=status).json['goal']['status'] == status
    assert db.get(TrainingPlan, 'now').status == 'ended'
    put('full', status='active')
    db.expire_all()
    assert db.get(TrainingPlan, 'now').status == 'active'
    assert db.get(TrainingPlan, 'old').status == 'replaced'


def test_reopening_a_goal_leaves_another_goals_current_plan_alone(db, put):
    put('full', status='missed')
    db.add(TrainingPlan(id='new', user_id='u1', goal_id='half', name='Half plan', status='active'))
    db.commit()
    put('full', status='active')
    assert db.get(TrainingPlan, 'now').status == 'ended'
    assert db.get(TrainingPlan, 'new').status == 'active'


def test_an_unknown_status_changes_nothing(db, put):
    assert put('full', name='Changed', status='failed').status_code == 400
    assert (db.get(Goal, 'full').name, db.get(Goal, 'full').status) == ('June marathon', 'active')


def test_the_coach_lists_only_active_goals(db, put):
    put('half', status='achieved')
    goals = plan_handler.PlanToolHandler(SimpleNamespace(id='u1'), None).execute_tool('list_goals', {})['goals']
    assert [g['id'] for g in goals] == ['full']
