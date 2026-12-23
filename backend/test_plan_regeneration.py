"""
Tests for structured-step persistence and partial plan regeneration.

Existing plans predate the ``structured_steps`` column, so Send to Watch falls
back to regex-parsing their descriptions. Regenerating fixes that, but a naive
full regeneration would delete completed workouts — and with them the athlete's
linked activities, AI feedback and actual metrics. ``regenerate_from`` rebuilds
only what has not happened yet.

The model is stubbed throughout: these tests cover the persistence and
keep/replace logic, not the coaching.
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import plan_generator
from models import Goal, TrainingPlan, TrainingWorkout


class _FakeUser:
    def __init__(self, id='user_1'):
        self.id = id


@pytest.fixture
def db_session(monkeypatch):
    """In-memory SQLite with plan_generator's SessionLocal patched to hand out
    this same session — the module calls SessionLocal() internally.

    close() is neutered for the duration: the production methods close the
    session they were given, which on a shared one would expunge the very rows
    the test is about to assert on.
    """
    from database import Base
    import models  # noqa: F401 — registers model classes on Base.metadata

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    real_close = session.close
    monkeypatch.setattr(session, 'close', lambda: None)
    monkeypatch.setattr(plan_generator, 'SessionLocal', lambda: session)
    yield session
    real_close()


@pytest.fixture
def generator(monkeypatch):
    """A PlanGenerator with the LLM and MCP handler stubbed out."""
    monkeypatch.setattr(plan_generator, 'get_llm_client', lambda: object())
    monkeypatch.setattr(plan_generator, 'MCPHandler', lambda *a, **kw: object())
    return plan_generator.PlanGenerator(_FakeUser(), object())


def _steps(distance_m=8000, pace='6:15-6:45/km'):
    return [{'type': 'interval', 'distance_m': distance_m, 'pace': pace}]


def _interval_steps():
    return [
        {'type': 'warmup', 'distance_m': 2000},
        {'type': 'repeat', 'reps': 6, 'steps': [
            {'type': 'interval', 'distance_m': 800, 'pace': '3:55-4:05/km'},
            {'type': 'recovery', 'duration_s': 90},
        ]},
        {'type': 'cooldown', 'distance_m': 1000},
    ]


# ── Persistence ──────────────────────────────────────────────────────


class TestBuildWorkout:
    def test_valid_steps_are_stored(self):
        w = plan_generator._build_workout('plan_1', {
            'week': 1, 'day': 1, 'type': 'intervals',
            'description': '6 x 800m', 'distance_km': 9.0,
            'target_pace': '3:55-4:05/km', 'steps': _interval_steps(),
        })
        assert w.structured_steps is not None
        stored = w.structured_steps['steps']
        assert [s['type'] for s in stored] == ['warmup', 'repeat', 'cooldown']
        assert stored[1]['reps'] == 6

    def test_missing_steps_stores_none_not_garbage(self):
        w = plan_generator._build_workout('plan_1', {
            'week': 1, 'day': 1, 'type': 'easy',
            'description': 'Easy 8k', 'distance_km': 8.0,
        })
        assert w.structured_steps is None

    def test_malformed_steps_are_rejected_not_stored(self):
        """Storing a half-valid list would push a wrong workout to the watch."""
        w = plan_generator._build_workout('plan_1', {
            'week': 1, 'day': 1, 'type': 'intervals',
            'description': '6 x 800m', 'distance_km': 9.0,
            'steps': [{'type': 'warmup', 'distance_m': 2000},
                      {'type': 'interval'}],  # no end condition
        })
        assert w.structured_steps is None

    def test_rest_day_needs_no_steps(self):
        w = plan_generator._build_workout('plan_1', {
            'week': 1, 'day': 0, 'type': 'rest',
            'description': 'Rest', 'distance_km': 0,
        })
        assert w.structured_steps is None
        assert w.workout_type == 'rest'

    def test_stored_steps_drive_the_garmin_payload(self):
        """The whole point: what is persisted is what the watch receives."""
        from garmin_workout import build_payload
        w = plan_generator._build_workout('plan_1', {
            'week': 1, 'day': 1, 'type': 'intervals',
            'description': 'description says something else entirely',
            'distance_km': 9.0, 'steps': _interval_steps(),
        })
        steps = build_payload(w)['workoutSegments'][0]['workoutSteps']
        assert steps[1]['numberOfIterations'] == 6
        assert steps[1]['workoutSteps'][0]['endConditionValue'] == 800


# ── Partial regeneration ─────────────────────────────────────────────


def _make_plan(db, start_date, weeks=8):
    goal = Goal(id='goal_1', user_id='user_1', name='Sub-21 5K',
                race_distance='5k', race_date=start_date + timedelta(weeks=weeks))
    plan = TrainingPlan(id='plan_1', user_id='user_1', goal_id='goal_1',
                        name='Test Plan', start_date=start_date,
                        total_weeks=weeks, status='active')
    db.add_all([goal, plan])
    db.flush()
    return plan


def _add_workout(db, week, day, wtype='easy', completed=False, **kw):
    w = TrainingWorkout(
        id=f'w_{week}_{day}', plan_id='plan_1', week_number=week, day_of_week=day,
        workout_type=wtype, description=f'wk{week} day{day}', distance_km=8.0,
        completed=completed, **kw)
    db.add(w)
    db.flush()
    return w


class TestRegenerationSplit:
    """Which workouts survive a regeneration."""

    def test_past_workouts_are_kept_future_replaced(self, db_session, generator):
        # Plan started 3 weeks ago; "today" is week 3, Wednesday.
        monday = datetime(2026, 9, 7)  # a Monday
        _make_plan(db_session, monday)
        for week in (1, 2, 3):
            for day in range(7):
                _add_workout(db_session, week, day)

        preview = generator.preview_regeneration('plan_1', datetime(2026, 9, 23).date())

        assert preview['from_week'] == 3
        assert preview['from_day'] == 2  # Wednesday
        # Weeks 1-2 whole (14), plus week 3 Mon and Tue
        assert preview['keeping'] == 16
        # Week 3 Wed through Sun
        assert len(preview['replacing']) == 5

    def test_completed_future_workout_is_never_discarded(self, db_session, generator):
        """A session run early is still training history."""
        monday = datetime(2026, 9, 7)
        _make_plan(db_session, monday)
        _add_workout(db_session, 3, 5, completed=True,
                     actual_distance_km=8.2, actual_avg_pace='6:20/km')
        _add_workout(db_session, 3, 6, completed=False)

        preview = generator.preview_regeneration('plan_1', datetime(2026, 9, 23).date())

        replacing = {(w['week'], w['day']) for w in preview['replacing']}
        assert (3, 5) not in replacing, 'completed workout must be kept'
        assert (3, 6) in replacing

    def test_regeneration_replaces_only_stale_rows(self, db_session, generator, monkeypatch):
        monday = datetime(2026, 9, 7)
        _make_plan(db_session, monday)
        done = _add_workout(db_session, 1, 1, completed=True,
                            actual_distance_km=8.4, actual_avg_pace='6:18/km',
                            workout_feedback='Solid effort.')
        _add_workout(db_session, 3, 2, wtype='intervals')
        _add_workout(db_session, 3, 3, wtype='easy')

        monkeypatch.setattr(generator, '_generate_with_ai', lambda *a, **kw: {
            'workouts': [
                {'week': 3, 'day': 2, 'type': 'intervals', 'description': 'new 6x800',
                 'distance_km': 9.0, 'steps': _interval_steps()},
                {'week': 3, 'day': 3, 'type': 'easy', 'description': 'new easy',
                 'distance_km': 8.0, 'steps': _steps()},
            ]
        })

        replaced, kept = generator.regenerate_from('plan_1', datetime(2026, 9, 23).date())

        assert (replaced, kept) == (2, 1)

        # History survived intact, metrics and all
        survivor = db_session.query(TrainingWorkout).filter_by(id=done.id).first()
        assert survivor is not None
        assert survivor.completed is True
        assert survivor.actual_avg_pace == '6:18/km'
        assert survivor.workout_feedback == 'Solid effort.'

        # Replacements carry structured steps
        fresh = db_session.query(TrainingWorkout).filter(
            TrainingWorkout.week_number == 3).all()
        assert len(fresh) == 2
        assert all(w.structured_steps for w in fresh)

    def test_no_duplicate_slot_when_model_regenerates_a_kept_workout(
            self, db_session, generator, monkeypatch):
        """A completed future workout is kept; the model may still return that
        slot. Inserting it would leave two workouts on the same day."""
        monday = datetime(2026, 9, 7)
        _make_plan(db_session, monday)
        _add_workout(db_session, 3, 5, completed=True)

        monkeypatch.setattr(generator, '_generate_with_ai', lambda *a, **kw: {
            'workouts': [
                {'week': 3, 'day': 5, 'type': 'long', 'description': 'new long',
                 'distance_km': 18.0, 'steps': _steps(18000)},
            ]
        })

        replaced, kept = generator.regenerate_from('plan_1', datetime(2026, 9, 23).date())

        assert replaced == 0
        assert kept == 1
        slots = db_session.query(TrainingWorkout).filter_by(
            week_number=3, day_of_week=5).all()
        assert len(slots) == 1, 'must not double-book a day'
        assert slots[0].completed is True

    def test_missing_plan_raises(self, db_session, generator):
        with pytest.raises(ValueError, match='Plan not found'):
            generator.preview_regeneration('nope')

    def test_plan_without_goal_raises(self, db_session, generator):
        plan = TrainingPlan(id='plan_2', user_id='user_1', goal_id=None,
                            name='Orphan', start_date=datetime(2026, 9, 7),
                            total_weeks=4, status='active')
        db_session.add(plan)
        db_session.flush()
        with pytest.raises(ValueError, match='no goal'):
            generator.preview_regeneration('plan_2')


class TestPlanMonday:
    def test_monday_start_stays_put(self):
        assert plan_generator.plan_monday(datetime(2026, 9, 7)).weekday() == 0
        assert plan_generator.plan_monday(datetime(2026, 9, 7)) == datetime(2026, 9, 7).date()

    def test_midweek_start_rolls_forward(self):
        # Wednesday 2026-09-09 -> Monday 2026-09-14
        assert plan_generator.plan_monday(datetime(2026, 9, 9)) == datetime(2026, 9, 14).date()

    def test_accepts_string(self):
        assert plan_generator.plan_monday('2026-09-07').weekday() == 0

    def test_matches_plan_handler(self):
        """plan_handler delegates here; the two must not drift apart."""
        from plan_handler import PlanToolHandler
        for d in (datetime(2026, 9, 7), datetime(2026, 9, 9), datetime(2026, 9, 13)):
            assert PlanToolHandler._plan_monday(d) == plan_generator.plan_monday(d)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])


# ── Athlete's requirements reach the plan writer ─────────────────────


class _CapturingLLM:
    """Records the system prompt and returns a minimal valid plan."""
    def __init__(self):
        self.system_prompt = None

    def converse_with_tool_handler(self, system_prompt=None, **kw):
        self.system_prompt = system_prompt
        return {'content': [{'text': '{"name": "p", "description": "d", "phase_type": "preparatory", '
                                     '"rationale": "r", "total_weeks": 2, "workouts": []}'}]}


class TestRequirements:
    GOAL = Goal(id='goal_1', user_id='user_1', name='Cork Marathon 2027', race_distance='marathon',
                race_date=datetime(2027, 6, 6), target_time_seconds=13200,
                notes='Cutback week every 3rd week. Cork half Feb 7 raced as a checkpoint.')

    def _prompt(self, generator, **kw):
        llm = _CapturingLLM()
        generator.llm = llm
        generator.mcp_handler = type('H', (), {'execute_tool': None})()
        generator._generate_with_ai(self.GOAL, 28, **kw)
        return llm.system_prompt

    def test_goal_notes_reach_the_prompt_as_overriding_the_defaults(self, generator):
        prompt = self._prompt(generator)
        assert "ATHLETE'S REQUIREMENTS" in prompt
        assert 'Cutback week every 3rd week' in prompt
        assert 'Cork half Feb 7' in prompt
        # The requirements come before the defaults they override
        assert prompt.index('Cutback week every 3rd week') < prompt.index('COACHING METHODOLOGY (defaults')

    def test_instructions_reach_the_prompt(self, generator):
        prompt = self._prompt(generator, instructions='2 hard days a week; strength on Wednesday')
        assert '2 hard days a week; strength on Wednesday' in prompt

    def test_rebuild_carries_instructions_and_notes(self, generator):
        prompt = self._prompt(generator, from_week=1, athlete_context='rebuild',
                              instructions='long-run HR cap 130')
        assert 'long-run HR cap 130' in prompt
        assert 'Cutback week every 3rd week' in prompt

    def test_no_block_without_notes_or_instructions(self, generator):
        llm = _CapturingLLM()
        generator.llm = llm
        generator.mcp_handler = type('H', (), {'execute_tool': None})()
        goal = Goal(id='g', user_id='user_1', name='10K', race_distance='10k',
                    race_date=datetime(2027, 1, 1), notes=None)
        generator._generate_with_ai(goal, 8)
        assert "ATHLETE'S REQUIREMENTS" not in llm.system_prompt
