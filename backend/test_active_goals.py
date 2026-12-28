"""The active goals as the coach and the activity reports are told them."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import activity_extractor
import coaching_prompt
import database
from active_goals import active_goals_text
from database import Base
from models import Goal, TrainingPlan, User

DAY = date(2026, 12, 28)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    monkeypatch.setattr(activity_extractor, 'SessionLocal', Session)
    s = Session()
    for uid in ('u1', 'u2'):
        s.add(User(id=uid, email=f'{uid}@example.com', name=uid))
    s.add_all([
        Goal(id='full', user_id='u1', name='June marathon', race_distance='marathon',
             race_date=datetime(2027, 6, 6)),
        Goal(id='half', user_id='u1', name='February half', race_distance='half',
             race_date=datetime(2027, 2, 7), target_time_seconds=6300),
        Goal(id='gone', user_id='u1', name='Old 10k', race_distance='10k',
             race_date=datetime(2026, 9, 1), status='achieved'),
        TrainingPlan(id='old', user_id='u1', goal_id='half', name='old', status='replaced'),
        TrainingPlan(id='now', user_id='u1', goal_id='full', name='now', status='active')])
    s.commit()
    yield s
    s.close()


def test_every_active_goal_and_the_one_the_plan_is_for(db):
    assert active_goals_text(db, 'u1', DAY) == (
        '- February half (half): 7 Feb 2027, 6 weeks away, target 1:45:00\n'
        '- June marathon (marathon): 6 Jun 2027, 23 weeks away. '
        'The current training plan is for this goal')


@pytest.mark.parametrize('days, text', [
    (13, '13 days away'), (1, '1 day away'), (0, 'race day'), (-1, 'race day has passed')])
def test_close_to_the_race(db, days, text):
    first = active_goals_text(db, 'u1', date(2027, 2, 7) - timedelta(days=days)).split('\n')[0]
    assert first == f'- February half (half): 7 Feb 2027, {text}, target 1:45:00'


def test_no_goals(db):
    assert active_goals_text(db, 'u2', DAY) is None


def test_the_chat_prompt_lists_them(db, monkeypatch, tmp_path):
    monkeypatch.setattr(coaching_prompt, 'CUSTOM_PROMPT_FILE', tmp_path / 'none.txt')
    prompt = coaching_prompt.get_system_message(user_id='u1')
    assert 'February half' in prompt and 'June marathon' in prompt and 'Old 10k' not in prompt
    assert '**Active Goals:**\nNone set' in coaching_prompt.get_system_message(user_id='u2')


def test_a_custom_prompt_with_the_old_variables_still_works(db, monkeypatch, tmp_path):
    custom = tmp_path / 'custom.txt'
    custom.write_text('{primary_goal} | {next_race_name} | {next_race_date}')
    monkeypatch.setattr(coaching_prompt, 'CUSTOM_PROMPT_FILE', custom)
    assert (coaching_prompt.get_system_message(user_id='u1')
            == 'February half in 1:45:00 | February half | 2027-02-07')


def test_reports_count_from_the_day_of_the_activity(db):
    goals = activity_extractor.get_coaching_context('u1', 1, '2027-01-24')['goals']
    assert '7 Feb 2027, 2 weeks away' in goals and 'June marathon' in goals
