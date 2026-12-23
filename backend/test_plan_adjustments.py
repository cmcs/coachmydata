"""
Tests for adapting a plan mid-block: skipping, rescheduling, rebuilding with
the athlete's reason, and the walk/hike load the coach reads before deciding.

The coach (the LLM) decides *what* to change; these cover what the app
enforces when applying it — one session per day, nothing rewritten that has
already happened, all-or-nothing batches, and an audit row for every change.
"""
import sqlite3
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import plan_generator
import plan_handler
from mcp_handler import recent_load
from models import Goal, PlanAdjustment, TrainingPlan, TrainingWorkout
from plan_handler import RescheduleError, apply_reschedule, set_skipped

# Week 1 starts on this Monday; "today" in these tests is its Tuesday.
MONDAY = datetime(2026, 9, 21)
TUESDAY = date(2026, 9, 22)


@pytest.fixture
def db(monkeypatch):
    from database import Base
    import models  # noqa: F401 — registers model classes on Base.metadata

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    real_close = session.close
    monkeypatch.setattr(session, 'close', lambda: None)
    monkeypatch.setattr(plan_generator, 'SessionLocal', lambda: session)
    monkeypatch.setattr(plan_handler, 'SessionLocal', lambda: session)
    yield session
    real_close()


def _week(db, user_id='user_1'):
    """A 2-week plan shaped like the real 5K Sharpening week 1:
    Mon rest, Tue intervals, Wed easy, Thu tempo, Fri cross-train, Sat long, Sun rest.
    Week 2 has only a Tuesday, leaving empty days to move into."""
    goal = Goal(user_id=user_id, name='5K', race_distance='5k',
                race_date=MONDAY + timedelta(weeks=8))
    db.add(goal)
    db.flush()
    plan = TrainingPlan(user_id=user_id, goal_id=goal.id, name='5K Sharpening',
                        start_date=MONDAY, total_weeks=2, status='active')
    db.add(plan)
    db.flush()
    rows = {}
    for day, wtype, km in [(0, 'rest', 0), (1, 'intervals', 9), (2, 'easy', 6),
                           (3, 'tempo', 7), (4, 'cross-train', 0), (5, 'long', 11),
                           (6, 'rest', 0)]:
        w = TrainingWorkout(plan_id=plan.id, week_number=1, day_of_week=day,
                            workout_type=wtype, description=f'{wtype} session',
                            distance_km=km, skipped=False,
                            structured_steps={'steps': [{'type': 'interval', 'distance_m': 5000}]}
                            if km else None)
        db.add(w)
        rows[wtype if wtype != 'rest' else f'rest{day}'] = w
    w2 = TrainingWorkout(plan_id=plan.id, week_number=2, day_of_week=1,
                         workout_type='intervals', description='4x1000', distance_km=10,
                         skipped=False)
    db.add(w2)
    rows['wk2_intervals'] = w2
    db.commit()
    return plan, rows


def _slot(w):
    return (w.week_number, w.day_of_week)


# ── Skipping ─────────────────────────────────────────────────────────


class TestSkip:
    def test_skip_records_reason_and_logs(self, db):
        plan, w = _week(db)
        set_skipped(db, 'user_1', w['intervals'].id, True, 'legs heavy after 21km hike')

        assert w['intervals'].skipped is True
        assert w['intervals'].skipped_reason == 'legs heavy after 21km hike'
        log = db.query(PlanAdjustment).one()
        assert log.kind == 'skip' and log.plan_id == plan.id
        assert 'intervals' in log.summary

    def test_unskip_clears_reason(self, db):
        _, w = _week(db)
        set_skipped(db, 'user_1', w['intervals'].id, True, 'tired')
        set_skipped(db, 'user_1', w['intervals'].id, False)

        assert w['intervals'].skipped is False
        assert w['intervals'].skipped_reason is None
        assert [a.kind for a in db.query(PlanAdjustment).order_by(PlanAdjustment.created_at)] \
            == ['skip', 'unskip']

    def test_other_users_workout_is_not_found(self, db):
        _, w = _week(db, user_id='someone_else')
        with pytest.raises(LookupError):
            set_skipped(db, 'user_1', w['intervals'].id, True, 'x')
        assert not w['intervals'].skipped

    def test_completed_session_cannot_be_skipped(self, db):
        _, w = _week(db)
        w['easy'].completed = True
        db.commit()
        with pytest.raises(ValueError):
            set_skipped(db, 'user_1', w['easy'].id, True, 'x')

    def test_skip_tool_reports_errors_instead_of_raising(self, db):
        handler = plan_handler.PlanToolHandler(type('U', (), {'id': 'user_1'})(), None)
        assert 'error' in handler.execute_tool('skip_workout', {'workout_id': 'nope', 'reason': 'x'})


# ── Rescheduling ─────────────────────────────────────────────────────


class TestReschedule:
    def test_move_into_empty_slot(self, db):
        plan, w = _week(db)
        apply_reschedule(db, plan, 'user_1',
                         [{'action': 'move', 'workout_id': w['tempo'].id, 'week': 2, 'day': 3}],
                         'shuffle', today=TUESDAY)

        assert _slot(w['tempo']) == (2, 3)
        assert w['tempo'].adjustment_note == 'Moved from Thu'

    def test_move_onto_occupied_day_is_rejected_and_nothing_changes(self, db):
        plan, w = _week(db)
        with pytest.raises(RescheduleError, match='two sessions'):
            apply_reschedule(db, plan, 'user_1',
                             [{'action': 'move', 'workout_id': w['long'].id, 'week': 1, 'day': 6}],
                             'x', today=TUESDAY)
        db.rollback()
        assert _slot(w['long']) == (1, 5)
        assert db.query(PlanAdjustment).count() == 0

    def test_swap_in_one_batch(self, db):
        """The long run to Sunday and Sunday's rest to Saturday — two moves."""
        plan, w = _week(db)
        apply_reschedule(db, plan, 'user_1', [
            {'action': 'move', 'workout_id': w['long'].id, 'week': 1, 'day': 6},
            {'action': 'move', 'workout_id': w['rest6'].id, 'week': 1, 'day': 5,
             'note': 'Keeps a day between intervals and long run'},
        ], 'legs recovering', today=TUESDAY)

        assert _slot(w['long']) == (1, 6)
        assert _slot(w['rest6']) == (1, 5)
        assert w['rest6'].adjustment_note == 'Keeps a day between intervals and long run'
        log = db.query(PlanAdjustment).one()
        assert log.kind == 'reschedule' and log.reason == 'legs recovering'
        assert len(log.changes) == 2

    def test_skip_then_replace_later_in_week(self, db):
        """The mockup flow: skip Tuesday, re-place its intervals on Friday
        instead of the cross-training, which moves to Wednesday instead of
        the easy run, which moves to Thursday instead of the tempo (dropped)."""
        plan, w = _week(db)
        set_skipped(db, 'user_1', w['intervals'].id, True, 'hike')
        apply_reschedule(db, plan, 'user_1', [
            {'action': 'delete', 'workout_id': w['tempo'].id},
            {'action': 'move', 'workout_id': w['easy'].id, 'week': 1, 'day': 3},
            {'action': 'move', 'workout_id': w['cross-train'].id, 'week': 1, 'day': 2},
            {'action': 'add', 'copy_from': w['intervals'].id, 'week': 1, 'day': 4},
        ], 'legs need two easy days', today=TUESDAY)

        week1 = {wk.day_of_week: wk for wk in db.query(TrainingWorkout).filter(
            TrainingWorkout.plan_id == plan.id, TrainingWorkout.week_number == 1)}
        assert week1[1].skipped and week1[1].workout_type == 'intervals'
        assert week1[2].workout_type == 'cross-train'
        assert week1[3].workout_type == 'easy'
        assert week1[4].workout_type == 'intervals'
        assert week1[4].adjustment_note == 'Moved from Tue'
        # The copy carries the original's watch steps (normalized on the way in).
        copied = week1[4].structured_steps['steps']
        assert [(st['type'], st['distance_m']) for st in copied] == [('interval', 5000)]
        assert 'tempo' not in {wk.workout_type for wk in week1.values()}

    @pytest.mark.parametrize('mutate, match', [
        (lambda w: setattr(w['easy'], 'completed', True), 'completed'),
        (lambda w: setattr(w['easy'], 'skipped', True), 'skipped'),
    ])
    def test_completed_or_skipped_sessions_are_frozen(self, db, mutate, match):
        plan, w = _week(db)
        mutate(w)
        db.commit()
        with pytest.raises(RescheduleError, match=match):
            apply_reschedule(db, plan, 'user_1',
                             [{'action': 'move', 'workout_id': w['easy'].id, 'week': 2, 'day': 2}],
                             'x', today=TUESDAY)

    def test_past_days_are_frozen(self, db):
        plan, w = _week(db)
        with pytest.raises(RescheduleError, match='past'):
            apply_reschedule(db, plan, 'user_1',
                             [{'action': 'move', 'workout_id': w['tempo'].id, 'week': 1, 'day': 0}],
                             'x', today=TUESDAY)
        with pytest.raises(RescheduleError, match='past'):
            apply_reschedule(db, plan, 'user_1',
                             [{'action': 'delete', 'workout_id': w['rest0'].id}],
                             'x', today=TUESDAY)

    def test_workout_from_another_plan_is_rejected(self, db):
        plan, _ = _week(db)
        _, other = _week(db, user_id='someone_else')
        with pytest.raises(RescheduleError, match='not on the active plan'):
            apply_reschedule(db, plan, 'user_1',
                             [{'action': 'delete', 'workout_id': other['easy'].id}],
                             'x', today=TUESDAY)

    def test_invalid_steps_are_rejected(self, db):
        plan, w = _week(db)
        with pytest.raises(RescheduleError, match='steps'):
            apply_reschedule(db, plan, 'user_1',
                             [{'action': 'modify', 'workout_id': w['easy'].id,
                               'steps': [{'type': 'interval'}]}],
                             'x', today=TUESDAY)

    def test_float_week_and_day_are_accepted(self, db):
        plan, w = _week(db)
        apply_reschedule(db, plan, 'user_1',
                         [{'action': 'move', 'workout_id': w['tempo'].id, 'week': 2.0, 'day': 3.0}],
                         'x', today=TUESDAY)
        assert _slot(w['tempo']) == (2, 3)


# ── Rebuild ──────────────────────────────────────────────────────────


class TestRebuild:
    def test_skipped_sessions_survive_and_reason_reaches_the_model(self, db, monkeypatch):
        monkeypatch.setattr(plan_generator, 'get_llm_client', lambda: object())
        monkeypatch.setattr(plan_generator, 'MCPHandler', lambda *a, **kw: object())
        gen = plan_generator.PlanGenerator(type('U', (), {'id': 'user_1'})(), object())
        plan, w = _week(db)
        w['intervals'].skipped = True
        w['intervals'].skipped_reason = 'hike'
        db.commit()

        seen = {}

        def fake_generate(goal, weeks, **kw):
            seen.update(kw)
            return {'workouts': [{'week': 1, 'day': 2, 'type': 'easy',
                                  'description': 'easy 5k', 'distance_km': 5}]}

        monkeypatch.setattr(gen, '_generate_with_ai', fake_generate)
        gen.regenerate_from(plan.id, TUESDAY, athlete_context='legs heavy after 21km hike')

        assert seen['athlete_context'] == 'legs heavy after 21km hike'
        assert [s.id for s in seen['skipped']] == [w['intervals'].id]
        survivors = db.query(TrainingWorkout).filter(TrainingWorkout.plan_id == plan.id).all()
        assert w['intervals'].id in {s.id for s in survivors}


# ── Walk/hike load ───────────────────────────────────────────────────


@pytest.fixture
def garmin_conn():
    conn = sqlite3.connect(':memory:')
    conn.executescript("""
        CREATE TABLE activity (activity_id INTEGER, activity_name TEXT, activity_type TEXT,
            start_time_local TEXT, distance_meters REAL, duration_seconds REAL,
            elevation_gain REAL, elevation_loss REAL, average_hr REAL);
        CREATE TABLE training_readiness (calendar_date TEXT, score REAL, level TEXT);
        CREATE TABLE sleep (calendar_date TEXT, sleep_score_overall INT, resting_heart_rate INT);
        INSERT INTO activity VALUES
          (1, 'Long run', 'running', '2026-09-19 09:00:00', 17400, 6720, 409, 396, 129),
          (2, 'County Cork Hiking', 'hiking', '2026-09-20 10:59:21', 21861, 19845, 718, 713, 84),
          (3, 'Evening walk', 'walking', '2026-09-20 19:00:00', 3000, 2400, 20, 20, 80),
          (4, 'Spin', 'cycling', '2026-09-21 07:00:00', 20000, 3600, 100, 100, 120),
          (5, 'Treadmill', 'treadmill_running', '2026-09-21 18:00:00', 5000, 1500, 0, 0, 140);
        INSERT INTO training_readiness VALUES ('2026-09-22', 79, 'HIGH');
        INSERT INTO sleep VALUES ('2026-09-22', 84, 44);
    """)
    yield conn
    conn.close()


class TestRecentLoad:
    def test_walks_and_hikes_count_as_distance_on_foot(self, garmin_conn):
        days = {d['date']: d for d in recent_load(garmin_conn, 4, today=TUESDAY)['days']}

        assert days['2026-09-19']['run_km'] == 17.4
        assert days['2026-09-20']['walk_hike_km'] == 24.9   # hike + evening walk
        assert days['2026-09-20']['run_km'] == 0.0
        hike = days['2026-09-20']['activities'][0]
        # garmin.db's 713 m is the watch's barometric figure: never passed on
        assert hike['type'] == 'hiking' and 'elevation_loss_m' not in hike
        # Cycling is listed but isn't distance on foot; treadmill running is running.
        assert days['2026-09-21']['walk_hike_km'] == 0.0
        assert days['2026-09-21']['run_km'] == 5.0

    def test_recovery_markers_join_by_day_and_missing_tables_are_tolerated(self, garmin_conn):
        # hrv and body_battery tables don't exist in this fixture.
        today = recent_load(garmin_conn, 1, today=TUESDAY)['days'][0]
        assert today['readiness'] == {'score': 79, 'level': 'HIGH'}
        assert today['sleep'] == {'score': 84, 'resting_hr': 44}
        assert 'hrv' not in today

    def test_days_is_clamped(self, garmin_conn):
        assert len(recent_load(garmin_conn, 500, today=TUESDAY)['days']) == 21
        assert len(recent_load(garmin_conn, 'x', today=TUESDAY)['days']) == 10
