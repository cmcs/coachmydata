"""
Tests for optional_session — which kind of extra work a day allows, the coach's
suggestion (LLM stubbed), equipment checks, caching, replacing and completion.
"""
import json
import sqlite3
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import optional_session as opt
from models import AthleteProfile, OptionalSession, TrainingPlan, TrainingWorkout, User

TUESDAY = date(2026, 10, 6)


@pytest.fixture
def db():
    from database import Base
    import models  # noqa: F401
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    session.add(User(id='u1', email='a@b.c', name='Aine'))
    session.add(AthleteProfile(user_id='u1', primary_sport='rowing', optional_session_minutes=25,
                               equipment_json=[{'item': 'dumbbells', 'label': 'Dumbbells',
                                                'note': 'pairs 5, 10, 12.5'}]))
    session.commit()
    yield session
    session.close()


@pytest.fixture
def garmin(tmp_path, monkeypatch):
    path = tmp_path / 'garmin.db'
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, start_time_local TEXT,
                               duration_seconds REAL);
        CREATE TABLE activity_exercise_sets (activity_id INTEGER, set_number INTEGER,
            exercise_name TEXT, exercise_category TEXT, reps INTEGER, weight REAL,
            duration_seconds REAL, raw_json TEXT);
    """)
    c.commit()
    monkeypatch.setattr(opt, 'garmin_db_for', lambda email: path)
    yield c
    c.close()


@pytest.fixture
def coach(monkeypatch):
    """Queue the coach's replies; records each call's messages"""
    replies, calls = [], []

    def fake(user, settings, messages, system_prompt):
        calls.append({'messages': messages, 'system': system_prompt})
        return json.dumps(replies.pop(0))
    monkeypatch.setattr(opt, '_ask_coach', fake)
    return SimpleNamespace(replies=replies, calls=calls)


USER = SimpleNamespace(id='u1', email='a@b.c')
STRENGTH = {'kind': 'strength', 'title': 'Upper body', 'minutes': 25, 'rationale': 'Rest day.',
            'exercises': [{'name': 'Dumbbell Floor Press', 'sets': 3, 'reps': 10, 'load_kg': 12.5, 'rest_s': 90}]}


def _plan(db, workout_type, skipped=False):
    db.add(TrainingPlan(id='p1', user_id='u1', name='Plan', status='active',
                        start_date=datetime(2026, 10, 5), total_weeks=4))
    db.add(TrainingWorkout(plan_id='p1', week_number=1, day_of_week=1, workout_type=workout_type,
                           description=f'{workout_type} session', skipped=skipped))
    db.commit()


class TestAllowedKinds:
    def test_easy_and_rest_days_allow_strength(self):
        assert opt.allowed_kinds(None, 0)[0] == 'strength'
        assert 'strength' in opt.allowed_kinds(SimpleNamespace(workout_type='easy', skipped=False), 1)

    def test_hard_days_get_mobility_or_nothing(self):
        assert opt.allowed_kinds(SimpleNamespace(workout_type='intervals', skipped=False), 0) == ['mobility', 'none']

    def test_a_skipped_hard_session_frees_the_day(self):
        assert 'strength' in opt.allowed_kinds(SimpleNamespace(workout_type='tempo', skipped=True), 0)

    def test_weekly_cap(self):
        assert 'strength' not in opt.allowed_kinds(None, opt.STRENGTH_PER_WEEK)

    def test_planned_session_follows_plan_calendar(self, db):
        _plan(db, 'intervals')
        assert opt.planned_session(db, 'u1', TUESDAY).workout_type == 'intervals'
        assert opt.planned_session(db, 'u1', date(2026, 10, 7)) is None


class TestEquipment:
    def test_flags_exercises_needing_unlisted_kit(self):
        ex = {'name': 'Barbell Back Squat', 'garmin_category': 'SQUAT', 'garmin_exercise': 'BARBELL_BACK_SQUAT'}
        assert opt.missing_equipment(ex, {'dumbbells'}) == 'barbell_rack'
        assert opt.missing_equipment(ex, {'barbell_rack'}) is None
        assert opt.missing_equipment(ex, {'gym'}) is None
        assert opt.missing_equipment({'name': 'Side Plank'}, set()) is None


class TestSuggestion:
    def test_generates_once_per_day_with_garmin_ids(self, db, garmin, coach):
        coach.replies.append(STRENGTH)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        assert s.kind == 'strength'
        assert s.exercises[0]['garmin_exercise'] == 'DUMBBELL_FLOOR_PRESS'
        assert opt.suggestion_for(db, USER, None, day=TUESDAY).id == s.id   # cached
        assert len(coach.calls) == 1
        user_text = coach.calls[0]['messages'][0]['content'][0]['text']
        assert 'Allowed kinds today: strength, mobility, cross_train, none' in user_text
        assert 'rower' in coach.calls[0]['system'] and '25 minutes' in coach.calls[0]['system']

    def test_hard_day_limits_the_coach(self, db, garmin, coach):
        _plan(db, 'intervals')
        coach.replies.append({'kind': 'mobility', 'title': 'Hips', 'minutes': 10, 'rationale': 'x',
                              'exercises': [{'name': 'Lunging Hip Flexor Stretch', 'sets': 2, 'seconds': 45}]})
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        assert s.kind == 'mobility'
        assert 'Allowed kinds today: mobility, none' in coach.calls[0]['messages'][0]['content'][0]['text']

    def test_missing_equipment_gets_one_retry(self, db, garmin, coach):
        barbell = dict(STRENGTH, exercises=[{'name': 'Barbell Back Squat', 'sets': 3, 'reps': 5, 'load_kg': 40}])
        coach.replies.extend([barbell, STRENGTH])
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        assert [e['name'] for e in s.exercises] == ['Dumbbell Floor Press']
        assert 'barbell_rack' in coach.calls[1]['messages'][-1]['content'][0]['text']

    def test_still_wrong_after_retry_keeps_only_doable_work(self, db, garmin, coach):
        mixed = dict(STRENGTH, exercises=STRENGTH['exercises'] + [{'name': 'Barbell Back Squat', 'sets': 3, 'reps': 5}])
        coach.replies.extend([mixed, mixed])
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        assert [e['name'] for e in s.exercises] == ['Dumbbell Floor Press']

    def test_disallowed_kind_twice_becomes_none(self, db, garmin, coach):
        _plan(db, 'long')
        coach.replies.extend([STRENGTH, STRENGTH])
        assert opt.suggestion_for(db, USER, None, day=TUESDAY).kind == 'none'

    def test_regenerate_replaces_and_asks_for_something_else(self, db, garmin, coach):
        coach.replies.extend([STRENGTH, dict(STRENGTH, title='Legs')])
        first = opt.suggestion_for(db, USER, None, day=TUESDAY)
        second = opt.regenerate(db, USER, None, first)
        assert first.status == 'replaced' and second.title == 'Legs'
        assert 'something different from: "Upper body"' in coach.calls[1]['messages'][0]['content'][0]['text']
        assert opt.suggestion_for(db, USER, None, day=TUESDAY).id == second.id


class TestCompletion:
    def test_strength_activity_that_day_completes_it(self, db, garmin, coach):
        coach.replies.append(STRENGTH)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        garmin.execute("INSERT INTO activity VALUES (7, 'strength_training', '2026-10-06 18:05:00', 1600)")
        garmin.execute("INSERT INTO activity_exercise_sets VALUES (7, 1, 'DUMBBELL_FLOOR_PRESS', 'BENCH_PRESS', 11, 12500, 40, '{}')")
        garmin.commit()

        assert opt.match_completion(db, USER, s) is True
        assert (s.status, s.activity_id) == ('done', '7')
        view = opt.to_dict(db, USER, s)
        assert view['done_exercises'][0]['sets'] == [{'reps': 11, 'kg': 12.5, 'seconds': None}]

    def test_a_run_does_not_complete_strength(self, db, garmin, coach):
        coach.replies.append(STRENGTH)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        garmin.execute("INSERT INTO activity VALUES (8, 'running', '2026-10-06 07:00:00', 1800)")
        garmin.commit()
        assert opt.match_completion(db, USER, s) is False and s.status == 'suggested'



class TestStrengthGoal:
    def _goal(self, db, goal):
        db.query(AthleteProfile).filter_by(user_id='u1').one().strength_goal = goal
        db.commit()

    def test_goal_reaches_the_coach(self, db, garmin, coach):
        self._goal(db, '5 strict chin-ups')
        coach.replies.append(STRENGTH)
        opt.suggestion_for(db, USER, None, day=TUESDAY)
        assert 'Their strength goal: "5 strict chin-ups".' in coach.calls[0]['messages'][0]['content'][0]['text']
        assert 'strength goal' in coach.calls[0]['system']

    def test_no_goal_no_goal_line(self, db, garmin, coach):
        coach.replies.append(STRENGTH)
        opt.suggestion_for(db, USER, None, day=TUESDAY)
        assert 'Their strength goal' not in coach.calls[0]['messages'][0]['content'][0]['text']

    def test_replace_today_drops_an_undone_suggestion_only(self, db, garmin, coach, monkeypatch):
        monkeypatch.setattr(opt, 'date', SimpleNamespace(today=lambda: TUESDAY, fromisoformat=date.fromisoformat))
        coach.replies.append(STRENGTH)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        opt.replace_today(db, 'u1')
        assert s.status == 'replaced'

        s.status = 'done'
        opt.replace_today(db, 'u1')
        assert s.status == 'done'

    def test_card_shows_the_goal_and_last_time_sets(self, db, garmin, coach):
        self._goal(db, '5 strict chin-ups')
        garmin.execute("INSERT INTO activity VALUES (5, 'strength_training', '2026-10-02 18:00:00', 1500)")
        garmin.execute("INSERT INTO activity_exercise_sets VALUES (5, 1, 'DUMBBELL_FLOOR_PRESS', 'BENCH_PRESS', 10, 10000, 40, '{}')")
        garmin.execute("INSERT INTO activity_exercise_sets VALUES (5, 2, 'DUMBBELL_FLOOR_PRESS', 'BENCH_PRESS', 9, 10000, 40, '{}')")
        # Logged on the session's own day: "last time" must not count it
        garmin.execute("INSERT INTO activity VALUES (6, 'strength_training', '2026-10-06 18:00:00', 1500)")
        garmin.execute("INSERT INTO activity_exercise_sets VALUES (6, 1, 'DUMBBELL_FLOOR_PRESS', 'BENCH_PRESS', 12, 12500, 40, '{}')")
        garmin.commit()
        coach.replies.append(STRENGTH)
        view = opt.to_dict(db, USER, opt.suggestion_for(db, USER, None, day=TUESDAY))
        assert view['strength_goal'] == '5 strict chin-ups'
        assert view['exercises'][0]['last'] == {
            'sets': [{'reps': 10, 'kg': 10.0, 'seconds': None},
                     {'reps': 9, 'kg': 10.0, 'seconds': None}],
            'date': '2026-10-02', 'source': 'watch'}

    def test_a_variant_note_is_kept_and_trimmed(self, db, garmin, coach):
        db.query(AthleteProfile).filter_by(user_id='u1').one().equipment_json = [
            {'item': 'pull_up_bar', 'label': 'Pull-up bar', 'note': ''}]
        db.commit()
        coach.replies.append(dict(STRENGTH, exercises=[
            {'name': 'Chin-up', 'sets': 3, 'reps': 2, 'rest_s': 120, 'note': '  Negatives: step up, lower over 4 s '},
            {'name': 'Plank', 'sets': 2, 'seconds': 45, 'note': ''}]))
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        assert [e['note'] for e in s.exercises] == ['Negatives: step up, lower over 4 s', None]
        assert '"note"' in coach.calls[0]['system'] and 'slow negatives' in coach.calls[0]['system']

    def test_new_exercise_has_no_last_time(self, db, garmin, coach):
        coach.replies.append(STRENGTH)
        view = opt.to_dict(db, USER, opt.suggestion_for(db, USER, None, day=TUESDAY))
        assert view['exercises'][0]['last'] is None and view['strength_goal'] is None


class TestWatchPayload:
    def _payload(self, exercises):
        from garmin_workout import build_strength_payload
        return build_strength_payload(SimpleNamespace(title='Upper body', minutes=25, exercises=exercises))

    def test_sets_reps_load_and_timed_holds(self):
        p = self._payload([
            {'name': 'Dumbbell Floor Press', 'garmin_category': 'BENCH_PRESS',
             'garmin_exercise': 'DUMBBELL_FLOOR_PRESS', 'sets': 3, 'reps': 10, 'load_kg': 12.5, 'rest_s': 90},
            {'name': 'Plank', 'garmin_category': 'PLANK', 'garmin_exercise': 'PLANK',
             'sets': 2, 'reps': None, 'seconds': 45, 'rest_s': 30},
        ])
        assert p['sportType']['sportTypeKey'] == 'strength_training'
        press, plank = p['workoutSegments'][0]['workoutSteps']
        assert press['numberOfIterations'] == 3
        work, rest = press['workoutSteps']
        assert (work['category'], work['exerciseName']) == ('BENCH_PRESS', 'DUMBBELL_FLOOR_PRESS')
        assert work['endCondition']['conditionTypeKey'] == 'reps' and work['endConditionValue'] == 10
        assert work['weightValue'] == 12.5                         # kg (garminconnect 0.3.22 stopped multiplying by 1000)
        assert rest['endConditionValue'] == 90
        hold = plank['workoutSteps'][0]
        assert hold['endCondition']['conditionTypeKey'] == 'time' and hold['endConditionValue'] == 45
        orders = [press['stepOrder'], work['stepOrder'], rest['stepOrder'],
                  plank['stepOrder'], *[s['stepOrder'] for s in plank['workoutSteps']]]
        assert orders == [1, 2, 3, 4, 5, 6]                        # unique across the segment

    def test_a_note_rides_on_the_watch_step(self):
        p = self._payload([{'name': 'Chin-up', 'garmin_category': 'PULL_UP', 'garmin_exercise': 'CHIN_UP',
                            'sets': 3, 'reps': 2, 'rest_s': 120, 'note': 'Negatives: step up, lower over 4 s'}])
        work = p['workoutSegments'][0]['workoutSteps'][0]['workoutSteps'][0]
        assert work['description'] == 'Negatives: step up, lower over 4 s'

    def test_unmatched_exercises_go_in_the_description(self):
        p = self._payload([
            {'name': 'Dumbbell Floor Press', 'garmin_category': 'BENCH_PRESS',
             'garmin_exercise': 'DUMBBELL_FLOOR_PRESS', 'sets': 3, 'reps': 10},
            {'name': 'Moon Squat', 'garmin_category': None, 'sets': 2, 'reps': 8},
        ])
        assert len(p['workoutSegments'][0]['workoutSteps']) == 1
        assert p['description'] == 'Upper body. Also: Moon Squat'

    def test_nothing_garmin_knows_means_no_payload(self):
        assert self._payload([{'name': 'Moon Squat', 'garmin_category': None, 'sets': 2, 'reps': 8}]) is None


TWO = {**STRENGTH, 'exercises': STRENGTH['exercises'] + [
    {'name': 'Side Plank with Leg Lift', 'sets': 2, 'seconds': 30, 'rest_s': 30}]}


class TestTicks:
    def test_ticking_everything_marks_it_done_and_unticking_undoes_it(self, db, garmin, coach):
        coach.replies.append(TWO)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        opt.set_checked(s, 0, True)
        assert s.status == 'suggested' and s.checked == [0]
        opt.set_checked(s, 1, True)
        assert s.status == 'done' and opt.all_ticked(s)
        opt.set_checked(s, 1, False)
        assert s.status == 'suggested' and s.checked == [0]

    def test_unticking_never_undoes_a_watch_completion(self, db, garmin, coach):
        coach.replies.append(TWO)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        garmin.execute("INSERT INTO activity VALUES (7, 'strength_training', '2026-10-06 18:05:00', 1600)")
        garmin.commit()
        assert opt.match_completion(db, USER, s)
        opt.set_checked(s, 0, True)
        opt.set_checked(s, 0, False)
        assert s.status == 'done'

    def test_a_watch_activity_still_links_to_a_ticked_off_session(self, db, garmin, coach):
        coach.replies.append(STRENGTH)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        opt.set_checked(s, 0, True)
        garmin.execute("INSERT INTO activity VALUES (7, 'strength_training', '2026-10-06 18:05:00', 1600)")
        garmin.commit()
        assert opt.match_completion(db, USER, s) and s.activity_id == '7'

    def test_bad_index_is_refused(self, db, garmin, coach):
        coach.replies.append(STRENGTH)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        with pytest.raises(ValueError):
            opt.set_checked(s, 5, True)

    def test_ticked_off_strength_counts_towards_the_week_once(self, db, garmin, coach):
        db.add(OptionalSession(user_id='u1', date='2026-10-05', kind='strength', status='done',
                               exercises=[{'name': 'x'}], checked=[0]))
        db.add(OptionalSession(user_id='u1', date='2026-10-04', kind='strength', status='done'))  # last week
        db.commit()
        assert opt.strength_done_between(db, garmin, 'u1', date(2026, 10, 5), TUESDAY) == 1
        # Also logged on the watch that day: one session, not two
        garmin.execute("INSERT INTO activity VALUES (7, 'strength_training', '2026-10-05 18:05:00', 1600)")
        garmin.commit()
        assert opt.strength_done_between(db, garmin, 'u1', date(2026, 10, 5), TUESDAY) == 1

        coach.replies.append(STRENGTH)
        opt.suggestion_for(db, USER, None, day=TUESDAY)
        assert 'Strength sessions logged this week (Mon-Sun): 1' in \
            coach.calls[0]['messages'][0]['content'][0]['text']


class TestSkipReasons:
    def test_reason_is_kept_and_validated(self, db, garmin, coach):
        coach.replies.append(STRENGTH)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        opt.dismiss(s, 'no_time')
        assert (s.status, s.skip_reason) == ('dismissed', 'no_time')
        opt.dismiss(s)
        assert s.skip_reason is None
        with pytest.raises(ValueError):
            opt.dismiss(s, 'bored')


class TestAnalysis:
    @pytest.fixture
    def free(self, monkeypatch):
        import llm_client
        calls = []

        class Free:
            def converse_with_tool_handler(self, **kw):
                calls.append(kw)
                return {'content': [{'text': ' Solid session. '}]}
        monkeypatch.setattr(llm_client, 'get_free_chat_client', lambda: Free())
        return calls

    def _ticked(self, db, coach):
        coach.replies.append(STRENGTH)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        opt.set_checked(s, 0, True)
        return s

    def test_note_once_everything_is_ticked(self, db, garmin, coach, free):
        s = self._ticked(db, coach)
        db.commit()
        assert opt.analyse(db, USER, s) == 'Solid session.'
        text = free[0]['messages'][0]['content'][0]['text']
        assert 'Dumbbell Floor Press: 3 x 10 @ 12.5 kg' in text
        assert 'Strength sessions done this week (Mon-Sun), this one included: 1' in text
        assert free[0]['tools'] == []
        opt.analyse(db, USER, s)
        assert len(free) == 1   # made once

    def test_nothing_until_everything_is_ticked(self, db, garmin, coach, free):
        coach.replies.append(TWO)
        s = opt.suggestion_for(db, USER, None, day=TUESDAY)
        opt.set_checked(s, 0, True)
        assert opt.analyse(db, USER, s) is None and not free

    def test_no_gemini_means_no_note_and_no_paid_fallback(self, db, garmin, coach, monkeypatch):
        import llm_client
        monkeypatch.setattr(llm_client, 'get_free_chat_client', lambda: None)
        monkeypatch.setattr(llm_client, 'get_llm_client', lambda: pytest.fail('paid model called'))
        s = self._ticked(db, coach)
        assert opt.analyse(db, USER, s) is None and s.status == 'done'

    def test_gemini_failure_is_skipped(self, db, garmin, coach, monkeypatch):
        import llm_client

        class Broken:
            def converse_with_tool_handler(self, **kw):
                raise RuntimeError('quota')
        monkeypatch.setattr(llm_client, 'get_free_chat_client', lambda: Broken())
        s = self._ticked(db, coach)
        assert opt.analyse(db, USER, s) is None and s.analysis is None


class TestHistory:
    def test_outcomes_left_items_reasons_and_weekly_strength(self, db, garmin):
        ex = [{'name': 'Leg Curl'}, {'name': 'Plank'}]
        db.add_all([
            OptionalSession(user_id='u1', date='2026-10-06', kind='strength', status='done',
                            exercises=ex, checked=[0, 1], analysis='Nice.'),
            OptionalSession(user_id='u1', date='2026-10-05', kind='mobility', status='suggested',
                            exercises=ex, checked=[1]),
            OptionalSession(user_id='u1', date='2026-10-03', kind='strength', status='dismissed',
                            exercises=ex, skip_reason='no_time'),
            OptionalSession(user_id='u1', date='2026-10-02', kind='strength', status='replaced', exercises=ex),
            OptionalSession(user_id='u1', date='2026-10-01', kind='none', status='suggested'),
        ])
        db.commit()
        garmin.execute("INSERT INTO activity VALUES (7, 'strength_training', '2026-09-30 18:05:00', 1600)")
        garmin.commit()

        h = opt.history(db, garmin, 'u1', days=14, today=TUESDAY)
        by_date = {s['date']: s for s in h['sessions']}
        assert '2026-10-01' not in by_date   # "no extras" days aren't suggestions
        assert by_date['2026-10-06']['outcome'] == 'done'
        assert by_date['2026-10-06']['completed_by'] == 'ticked off'
        assert by_date['2026-10-06']['coach_note'] == 'Nice.'
        assert by_date['2026-10-05']['outcome'] == 'partly done'
        assert by_date['2026-10-05']['not_ticked'] == ['Leg Curl']
        assert by_date['2026-10-03']['skip_reason'] == 'no time'
        assert by_date['2026-10-02']['outcome'] == 'replaced'
        assert h['skip_reasons'] == {'no time': 1}
        assert h['outcomes_by_kind']['strength'] == {'done': 1, 'dismissed': 1, 'replaced': 1}
        assert h['strength_per_week'] == [{'week_start': '2026-10-05', 'strength_sessions': 1},
                                          {'week_start': '2026-09-28', 'strength_sessions': 1}]
