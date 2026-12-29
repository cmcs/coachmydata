"""Another athlete's goal or workout can't be used, even with its id; and the
app won't start without a key to sign logins"""
import os
import subprocess
import sys
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import garmin_connect_api
import plan_generator
import plan_handler
from errors import UserError
from models import Base, Goal, TrainingPlan, TrainingWorkout, User, UserSettings


@pytest.fixture
def client(monkeypatch):
    """Requests as `client.user`; u1 owns the goal and the workout"""
    import app as app_module
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    for module in (app_module, plan_generator, plan_handler):
        monkeypatch.setattr(module, 'SessionLocal', Session)
    s = Session()
    for uid in ('u1', 'u2'):
        s.add_all([User(id=uid, email=f'{uid}@example.com'),
                   UserSettings(user_id=uid, garmin_email='g', garmin_password_encrypted='x',
                                garmin_data_dir='/nowhere')])
    s.add_all([Goal(id='g', user_id='u1', name='Race', race_distance='10k', race_date=datetime(2027, 6, 6)),
               TrainingPlan(id='p', user_id='u1', goal_id='g', name='Plan', status='active'),
               TrainingWorkout(id='w', plan_id='p', week_number=1, day_of_week=0, workout_type='easy',
                               description='Easy run')])
    s.commit()
    s.close()
    c = app_module.app.test_client()
    c.user = 'u1'
    monkeypatch.setattr(app_module, 'get_current_user',
                        lambda: SimpleNamespace(id=c.user, email=f'{c.user}@example.com'))
    monkeypatch.setattr(plan_generator, 'get_llm_client', lambda: None)

    def writer(self, goal, *a, **k):
        raise UserError(f'plan writer reached for {goal.id}')
    monkeypatch.setattr(plan_generator.PlanGenerator, '_generate_with_ai', writer)
    return c


def test_a_workout_is_sent_only_by_its_owner(client, monkeypatch):
    sent = []
    monkeypatch.setattr(garmin_connect_api, 'push_workout_via_selenium',
                        lambda settings, workout, **k: sent.append(workout.id) or 1)
    client.user = 'u2'
    assert client.post('/api/workouts/w/send-to-garmin', json={}).status_code == 404 and sent == []
    client.user = 'u1'
    assert client.post('/api/workouts/w/send-to-garmin', json={}).status_code == 200 and sent == ['w']


def test_a_plan_is_generated_only_for_the_athletes_own_goal(client):
    def coach():
        user = SimpleNamespace(id=client.user, email=f'{client.user}@example.com')
        return plan_handler.PlanToolHandler(user, None).execute_tool('generate_training_plan', {'goal_id': 'g'})
    client.user = 'u2'
    assert client.post('/api/goals/g/generate-plan').json == {'error': 'Goal not found'}
    assert coach() == {'error': 'Goal not found'}
    client.user = 'u1'
    assert client.post('/api/goals/g/generate-plan').json == {'error': 'plan writer reached for g'}
    assert coach() == {'error': 'plan writer reached for g'}


def test_the_app_refuses_to_start_without_a_secret_key(tmp_path):
    # Blank rather than unset: load_dotenv would fill an unset one from a real .env
    env = {**os.environ, 'FLASK_SECRET_KEY': '', 'DATA_DIR': str(tmp_path),
           'DATABASE_URL': f'sqlite:///{tmp_path}/app.db'}
    run = subprocess.run([sys.executable, '-c', 'import app'], env=env, capture_output=True, text=True,
                         cwd=os.path.dirname(os.path.abspath(__file__)))
    assert run.returncode != 0 and 'FLASK_SECRET_KEY is not set' in run.stderr
