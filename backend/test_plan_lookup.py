"""get_training_plan is kept small: grouped by week, a range of weeks on
request, and no empty or repeated fields"""
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, TrainingPlan, TrainingWorkout, User


@pytest.fixture
def lookup(monkeypatch):
    import plan_handler
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(plan_handler, 'SessionLocal', Session)
    db = Session()
    db.add_all([User(id='u1', email='a@example.com'), User(id='u2', email='b@example.com')])
    db.add(TrainingPlan(id='p1', user_id='u1', name='Plan', status='active', total_weeks=4))
    for week in range(1, 5):
        db.add(TrainingWorkout(id=f'w{week}mon', plan_id='p1', week_number=week, day_of_week=0,
                               workout_type='rest', description='Rest', distance_km=0))
        db.add(TrainingWorkout(id=f'w{week}tue', plan_id='p1', week_number=week, day_of_week=1,
                               workout_type='tempo', description='3 x 2 km', distance_km=10,
                               target_pace='5:00/km', completed=week == 1, skipped=week == 2,
                               skipped_reason='tired' if week == 2 else None,
                               adjustment_note='Moved from Wed' if week == 3 else None))
    db.commit()
    db.close()

    def call(user='u1', **params):
        return plan_handler.PlanToolHandler(SimpleNamespace(id=user), None).execute_tool(
            'get_training_plan', {'plan_id': 'p1', **params})
    return call


def _weeks(out):
    return [w['week_number'] for w in out['weeks']]


def test_the_whole_plan_by_default(lookup):
    out = lookup()
    assert _weeks(out) == [1, 2, 3, 4] and out['plan']['total_weeks'] == 4
    assert [w['id'] for w in out['weeks'][3]['workouts']] == ['w4mon', 'w4tue']


@pytest.mark.parametrize('params, weeks', [
    ({'from_week': 2, 'to_week': 3}, [2, 3]),
    ({'from_week': 3}, [3, 4]),
    ({'to_week': 1}, [1]),
    ({'from_week': 9}, []),
])
def test_only_the_weeks_asked_for(lookup, params, weeks):
    out = lookup(**params)
    assert _weeks(out) == weeks
    assert out['plan']['total_weeks'] == 4  # still says how long the plan is


def test_empty_fields_are_left_out_but_monday_and_0_km_are_not(lookup):
    assert lookup(from_week=4)['weeks'][0]['workouts'] == [
        {'id': 'w4mon', 'day_of_week': 0, 'workout_type': 'rest', 'description': 'Rest', 'distance_km': 0},
        {'id': 'w4tue', 'day_of_week': 1, 'workout_type': 'tempo', 'description': '3 x 2 km',
         'distance_km': 10, 'target_pace': '5:00/km'},
    ]


def test_what_happened_to_a_workout_is_kept(lookup):
    done, skipped, moved = (w['workouts'][1] for w in lookup(to_week=3)['weeks'])
    assert done['completed'] is True and 'skipped' not in done
    assert skipped['skipped'] is True and skipped['skipped_reason'] == 'tired' and 'completed' not in skipped
    assert moved['adjustment_note'] == 'Moved from Wed'


def test_another_athletes_plan_is_not_found(lookup):
    assert lookup(user='u2') == {'error': 'Plan not found'}
