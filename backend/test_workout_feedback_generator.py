"""
Tests for workout auto-matching / feedback generation.

Covers the bug where an annotated target_pace (e.g. '4:00-4:12/km (work laps)')
crashed _build_splits_text with a TypeError, which — because the crash happened
outside any per-workout try/except — discarded the entire batch of matches for
that sync, silently, every time.
"""
import os
import sys
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(__file__))

import workout_feedback_generator as wfg
from workout_feedback_generator import (
    _parse_target_range, _build_splits_text, _summarise_work_laps,
    _rep_distance_m, _is_recovery_lap, _generate_feedback, _has_interval_pattern,
    generate_feedback_for_user, _fetch_activity_from_garmin_db, _fmt_pace,
)


# All 77 distinct TrainingWorkout.target_pace values found in production
# (data/app.db, both user accounts) at the time of the fix. Annotated forms
# like '(work laps)', '(tempo laps)', '(strides: ...)' and embedded sub-ranges
# like '(5:30-5:45/km final 3 km)' are what the plan generator actually emits
# for intervals/tempo/long workouts — the un-annotated 'M:SS-M:SS/km' form
# used in earlier ad-hoc parsing was only ever half the real data.
REAL_TARGET_PACES = [
    '10:00-11:00/km',
    '10:00-11:00/km (last km: 8:00/km)',
    '10:00-11:00/km (strides: 6:30/km)',
    '10:00-11:30/km',
    '10:15-11:15/km',
    '10:30-11:30/km',
    '10:30-11:30/km (strides: 6:00/km)',
    '10:30-11:30/km (strides: 7:15/km)',
    '10:30-11:30/km (strides: 7:30/km)',
    '10:30-11:30/km (strides: 7:45/km)',
    '10:30-12:00/km',
    '11:00-12:00/km',
    '11:00-12:00/km (strides: 8:00/km)',
    '11:00-12:30/km',
    '11:00/km easy, 6:00/km intervals',
    '11:00/km easy, 6:45-7:15/km intervals',
    '11:00/km easy, 7:00-7:30/km intervals',
    '11:00/km easy, 7:15-7:45/km intervals',
    '11:00/km easy, 7:30-8:00/km intervals',
    '11:00/km easy, 7:30-8:00/km tempo',
    '11:00/km easy, 7:45-8:15/km tempo',
    '11:00/km easy, 8:00-8:30/km tempo',
    '11:00/km easy, 8:15-8:45/km tempo',
    '11:00/km easy, 8:30-9:00/km tempo',
    '11:00/km easy, 8:45-9:15/km tempo',
    '11:00/km easy, 9:00-9:30/km tempo',
    '11:30-12:30/km',
    '3:55-4:05/km (work laps)',
    '3:58-4:08/km (work laps)',
    '4:00-4:10/km (work laps)',
    '4:00-4:12/km (work laps)',
    '4:05-4:15/km (work laps)',
    '4:10-4:20/km (work laps)',
    '4:11/km (avg)',
    '4:30-4:40/km (tempo laps)',
    '4:35-4:45/km (tempo laps)',
    '4:40-4:50/km (tempo laps)',
    '4:45-4:55/km (tempo laps)',
    '4:50-5:00/km (tempo laps)',
    '6:00/km',
    '6:15-6:35/km',
    '6:15-6:35/km (5:30-5:45/km final 3 km)',
    '6:15-6:35/km (5:30-5:50/km middle 5 km)',
    '6:20-6:40/km',
    '6:20-6:45/km',
    '6:25-6:45/km',
    '6:30-6:50/km',
    '6:30-7:00/km (strides at 4:10/km)',
    '7:00-7:20/km',
    '7:00-7:30/km',
    '7:00-7:45/km',
    '7:00-8:00/km',
    '7:00/km',
    '7:10-7:25/km',
    '7:10-7:30/km',
    '7:15-7:30/km',
    '7:20-7:30/km',
    '7:20-7:40/km',
    '7:20-7:50/km',
    '7:24/km',
    '7:30-8:00/km',
    '8:00-8:30/km',
    '8:00-8:45/km',
    '8:00-9:00/km',
    '8:10-8:40/km',
    '8:15-9:15/km',
    '8:20-8:50/km',
    '8:30-9:00/km',
    '8:30-9:30/km',
    '9:00-10:00/km',
    '9:00-9:30/km',
    '9:15-10:15/km',
    '9:30-10:30/km',
    '9:30-11:00/km',
    '9:45-10:45/km',
    '9:45-11:00/km',
    'n/a',
]


def _secs(m, s):
    return m * 60 + s


class TestParseTargetRange:
    """_parse_target_range replaces the five duplicate ad-hoc parsers that
    used to live in this module, none of which handled the annotated forms
    the plan generator actually produces."""

    @pytest.mark.parametrize('value', REAL_TARGET_PACES)
    def test_never_raises_on_real_data(self, value):
        _parse_target_range(value)  # must not raise, for any real target_pace

    def test_plain_range(self):
        assert _parse_target_range('6:15-6:35/km') == (_secs(6, 15), _secs(6, 35))

    def test_annotated_work_laps(self):
        # This exact value crashed _build_splits_text in production with
        # "TypeError: '<=' not supported between instances of 'int' and
        # 'NoneType'" — the second bound ('4:12 (work laps)') failed to
        # parse, leaving target_slow as None while target_fast stayed set.
        assert _parse_target_range('4:00-4:12/km (work laps)') == (_secs(4, 0), _secs(4, 12))

    def test_annotated_sub_range_is_ignored(self):
        # The embedded 'final 3 km' pace must not leak into the parsed range —
        # only the leading M:SS-M:SS is meaningful for lap classification.
        assert _parse_target_range('6:15-6:35/km (5:30-5:45/km final 3 km)') == (_secs(6, 15), _secs(6, 35))

    def test_single_pace_with_annotation(self):
        assert _parse_target_range('4:11/km (avg)') == (_secs(4, 11), _secs(4, 11))

    def test_na_and_missing(self):
        assert _parse_target_range('n/a') == (None, None)
        assert _parse_target_range(None) == (None, None)
        assert _parse_target_range('') == (None, None)

    def test_mixed_free_form_is_declined_not_guessed(self):
        # Two paces outside parentheses ('easy' vs 'intervals') — parsing this
        # as a single 6:00-11:00 range would mislabel every lap as [WORK].
        assert _parse_target_range('11:00/km easy, 6:00/km intervals') == (None, None)


def _lap(pace, dist_m=1000, avg_hr=150, max_hr=160):
    return {
        'lap': 1, 'dist_m': dist_m, 'duration': '4:00', 'avg_hr': avg_hr,
        'max_hr': max_hr, 'cadence': 180, 'pace': pace, 'power': None, 'resp': None,
    }


class TestBuildSplitsText:
    def test_annotated_target_does_not_raise(self):
        """Direct regression for the production crash."""
        splits = [_lap('4:05/km'), _lap('6:30/km')]
        text = _build_splits_text(splits, '4:00-4:12/km (work laps)')
        assert '4:05/km [WORK]' in text
        assert '6:30/km [easy]' in text

    def test_plain_target(self):
        text = _build_splits_text([_lap('6:20/km')], '6:15-6:35/km')
        assert '[WORK]' in text

    def test_no_target_labels_nothing(self):
        text = _build_splits_text([_lap('6:20/km')], 'n/a')
        assert '[WORK]' not in text and '[easy]' not in text


class TestSummariseWorkLaps:
    def test_annotated_target_returns_summary(self):
        splits = [_lap('4:05/km'), _lap('4:08/km'), _lap('6:30/km')]
        summary = _summarise_work_laps(splits, '4:00-4:12/km (work laps)')
        assert summary is not None
        assert summary['count'] == 2

    def test_no_target_returns_none(self):
        assert _summarise_work_laps([_lap('4:05/km')], 'n/a') is None


class TestRepDistanceM:
    """_rep_distance_m parses the prescribed single-rep distance out of the
    free-text description, reusing garmin_workout._parse_interval_workout
    (the same parser Send-to-Watch relies on) rather than duplicating it."""

    def test_extracts_from_real_description(self):
        desc = ('Warm-up: 2 km easy at 6:20-6:40/km. Main set: 6 x 800m at '
                '4:00-4:12/km with 90s jog recovery. Cool-down: 1.5 km easy at 6:30/km.')
        assert _rep_distance_m('intervals', desc) == 800

    def test_non_interval_workout_returns_none(self):
        # A tempo workout with reps in its description isn't rep-structured
        # the same way — recovery-lap detection only applies to 'intervals'.
        assert _rep_distance_m('tempo', '6 x 800m at 4:00-4:12/km') is None

    def test_no_description_returns_none(self):
        assert _rep_distance_m('intervals', None) is None
        assert _rep_distance_m('intervals', '') is None

    def test_unparseable_description_returns_none(self):
        assert _rep_distance_m('intervals', 'Just run hard today.') is None


class TestIsRecoveryLap:
    def test_short_lap_is_recovery(self):
        assert _is_recovery_lap({'dist_m': 153}, rep_distance_m=800) is True

    def test_full_distance_lap_is_not_recovery(self):
        assert _is_recovery_lap({'dist_m': 800}, rep_distance_m=800) is False

    def test_auto_lap_warmup_cooldown_is_not_recovery(self):
        # A ~1km auto-lap is close to (or exceeds) a full rep distance —
        # it's a real running segment, not a short fixed-time recovery jog.
        assert _is_recovery_lap({'dist_m': 1000}, rep_distance_m=800) is False

    def test_no_rep_distance_never_flags_recovery(self):
        assert _is_recovery_lap({'dist_m': 150}, rep_distance_m=None) is False


# An easy 6 km run (Garmin activity 24465810636) that was never matched to its
# easy session: the 59m first lap and 18m last lap stretched the pace range past
# 30s/km, so it read as intervals and the easy workout rejected it.
EASY_RUN_WITH_STUB_LAPS = [
    {'dist_m': 59, 'pace': '5:41/km'},
    {'dist_m': 1000, 'pace': '6:06/km'},
    {'dist_m': 1000, 'pace': '6:22/km'},
    {'dist_m': 1000, 'pace': '5:57/km'},
    {'dist_m': 1000, 'pace': '6:23/km'},
    {'dist_m': 1000, 'pace': '6:19/km'},
    {'dist_m': 941, 'pace': '6:22/km'},
    {'dist_m': 18, 'pace': '7:04/km'},
]


class TestHasIntervalPattern:
    def test_stub_laps_do_not_make_an_easy_run_look_like_intervals(self):
        assert _has_interval_pattern(EASY_RUN_WITH_STUB_LAPS) is False

    def test_real_intervals_with_short_recovery_laps_still_detected(self):
        assert _has_interval_pattern(REAL_INTERVAL_SPLITS) is True


# The exact splits from the production incident: a 6x800m intervals workout
# whose auto-generated feedback said "Recovery jogs were too aggressive
# (9:45-10:45/km vs. planned 90s easy pace ~6:30/km)... dial back recovery
# to preserve energy" — nonsensical, since recovery here is a fixed 90s
# jog/walk between 800m reps and its "pace" is just ~150m divided by that
# fixed time, not a measure of effort. (Garmin activity 24366744387.)
REAL_INTERVAL_SPLITS = [
    {'lap': 3, 'dist_m': 800, 'duration': '3:30', 'pace': '4:23/km', 'avg_hr': 172, 'max_hr': 178, 'cadence': 180, 'power': None, 'resp': None},
    {'lap': 4, 'dist_m': 153, 'duration': '1:30', 'pace': '9:46/km', 'avg_hr': 155, 'max_hr': 172, 'cadence': 120, 'power': None, 'resp': None},
    {'lap': 5, 'dist_m': 800, 'duration': '3:32', 'pace': '4:25/km', 'avg_hr': 173, 'max_hr': 179, 'cadence': 180, 'power': None, 'resp': None},
    {'lap': 6, 'dist_m': 146, 'duration': '1:30', 'pace': '9:45/km', 'avg_hr': 156, 'max_hr': 173, 'cadence': 118, 'power': None, 'resp': None},
    {'lap': 7, 'dist_m': 800, 'duration': '3:24', 'pace': '4:14/km', 'avg_hr': 175, 'max_hr': 180, 'cadence': 182, 'power': None, 'resp': None},
    {'lap': 8, 'dist_m': 146, 'duration': '1:30', 'pace': '10:16/km', 'avg_hr': 154, 'max_hr': 174, 'cadence': 116, 'power': None, 'resp': None},
]
REAL_INTERVAL_DESCRIPTION = (
    'Warm-up: 2 km easy at 6:20-6:40/km. Main set: 6 x 800m at 4:00-4:12/km '
    'with 90s jog recovery. Cool-down: 1.5 km easy at 6:30/km.'
)
REAL_INTERVAL_TARGET_PACE = '4:00-4:12/km (work laps)'


class TestRecoveryLapRegression:
    """Direct regression for the production incident described above."""

    def test_recovery_laps_are_flagged_and_hide_their_pace(self):
        rep_m = _rep_distance_m('intervals', REAL_INTERVAL_DESCRIPTION)
        assert rep_m == 800

        text = _build_splits_text(REAL_INTERVAL_SPLITS, REAL_INTERVAL_TARGET_PACE, rep_m)

        # Recovery laps: flagged, shown as distance-in-duration, never as a pace.
        assert '153m in 1:30 [RECOVERY' in text
        assert '9:46/km' not in text
        assert '10:16/km' not in text

        # Work laps: unaffected, still shown and labelled normally.
        assert '800m @ 4:23/km [WORK]' in text
        assert '800m @ 4:14/km [WORK]' in text

    def test_recovery_laps_excluded_from_quality_summary(self):
        rep_m = _rep_distance_m('intervals', REAL_INTERVAL_DESCRIPTION)
        summary = _summarise_work_laps(REAL_INTERVAL_SPLITS, REAL_INTERVAL_TARGET_PACE, rep_m)
        assert summary['count'] == 3  # the three 800m reps only, never the recovery jogs

    def test_prompt_never_exposes_recovery_pace_to_the_llm(self):
        """The prompt _generate_feedback sends to the LLM must not contain a
        recovery lap's pace figure, and must explicitly warn it off judging one —
        this is what actually stops the LLM inventing advice like "dial back
        recovery pace", not just a hope that it infers it from context."""
        planned = {
            'workout_type': 'intervals',
            'distance_km': 9.0,
            'target_pace': REAL_INTERVAL_TARGET_PACE,
            'description': REAL_INTERVAL_DESCRIPTION,
        }
        actual = {
            'distance_km': 6.79, 'duration': '38:37', 'avg_hr': 160, 'avg_pace': '5:41/km',
            'avg_cadence': 165, 'aerobic_te': 3.5, 'anaerobic_te': 2.0,
            'splits': REAL_INTERVAL_SPLITS,
        }
        captured = {}

        class FakeLLM:
            model_lite = 'fake'
            def converse_with_tool_handler(self, **kwargs):
                captured['prompt'] = kwargs['messages'][0]['content'][0]['text']
                return {'content': [{'text': 'stub'}]}

        _generate_feedback(FakeLLM(), planned, actual)

        prompt = captured['prompt']
        assert '9:46/km' not in prompt
        assert '10:16/km' not in prompt
        assert 'RECOVERY' in prompt
        assert 'fixed-time' in prompt.lower()


class _FakeUser:
    def __init__(self, id, email='user@example.com'):
        self.id = id
        self.email = email


@pytest.fixture
def db_session():
    """In-memory SQLite session sharing the app's real models, so
    generate_feedback_for_user's ORM queries run against real tables."""
    from database import Base
    import models  # noqa: F401 — registers model classes on Base.metadata

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


class TestBatchIsolation:
    """generate_feedback_for_user must not let one bad workout (an
    unparseable pace, an LLM error, anything) roll back matches already
    committed earlier in the same run — that was the actual production bug:
    zero commits ever happened once the first intervals/tempo workout was hit."""

    def test_one_failure_does_not_undo_earlier_matches(self, db_session, tmp_path, monkeypatch):
        from models import TrainingPlan, TrainingWorkout

        # Two Tuesdays ago, so both workout dates are safely in the past
        # regardless of when this test actually runs.
        today = datetime.now().date()
        monday = today - timedelta(days=today.weekday() + 7)
        plan_start = datetime(monday.year, monday.month, monday.day)

        plan = TrainingPlan(
            id='plan_test', user_id='user_test', name='Test Plan',
            start_date=plan_start, total_weeks=1, status='active',
        )
        w1 = TrainingWorkout(
            id='w1', plan_id='plan_test', week_number=1, day_of_week=1,
            workout_type='intervals', description='intervals day',
            distance_km=8.0, target_pace='4:00-4:12/km (work laps)',
        )
        w2 = TrainingWorkout(
            id='w2', plan_id='plan_test', week_number=1, day_of_week=2,
            workout_type='easy', description='easy day',
            distance_km=6.0, target_pace='6:20-6:45/km',
        )
        db_session.add_all([plan, w1, w2])
        db_session.commit()

        # Existence is all generate_feedback_for_user checks up front; the
        # fetch itself is monkeypatched below so the file's contents don't matter.
        # garmin_db_for() derives its path from DATA_DIR + the user's email.
        monkeypatch.setenv('DATA_DIR', str(tmp_path))
        garmin_db_dir = tmp_path / 'garmin' / 'user@example.com'
        garmin_db_dir.mkdir(parents=True)
        (garmin_db_dir / 'garmin.db').touch()

        def fake_fetch(garmin_db_path, activity_id=None, date=None, workout_type=None, exclude_ids=()):
            return {
                'activity_id': f'act-{date}', 'distance_km': 6.0, 'duration': '30:00',
                'avg_hr': 150, 'max_hr': 160, 'avg_pace': '6:00/km', 'avg_cadence': 180,
                'aerobic_te': 3.0, 'anaerobic_te': 1.0, 'splits': [_lap('6:00/km')],
            }

        call_count = {'n': 0}

        def fake_generate_feedback(llm_client, planned, actual):
            call_count['n'] += 1
            if call_count['n'] == 1:
                raise RuntimeError('simulated feedback failure')
            return 'stub feedback'

        import llm_client
        monkeypatch.setattr(wfg, '_fetch_activity_from_garmin_db', fake_fetch)
        monkeypatch.setattr(wfg, '_generate_feedback', fake_generate_feedback)
        monkeypatch.setattr(llm_client, 'get_llm_client', lambda: object())

        summary = generate_feedback_for_user(
            _FakeUser('user_test'), object(), db_session
        )

        assert summary['matched'] == 2, "both workouts should be matched despite one feedback failure"
        assert len(summary['errors']) == 1
        assert summary['errors'][0][0] in ('w1', 'w2')

        # The workout whose feedback call failed must still be marked
        # complete — matching was committed before feedback was attempted.
        assert w1.completed
        assert w2.completed


if __name__ == '__main__':
    pytest.main([__file__, '-v'])


class TestEasyRunMatching:
    """An easy/long session must not reject the day's only run because its
    lap paces spread past 30s/km — e.g. a slow first km on a recovery run."""

    UNEVEN_EASY_LAPS = [(1000, 6.55 * 60), (1000, 6.1 * 60), (1000, 6.0 * 60),
                        (1000, 6.05 * 60), (1000, 5.95 * 60)]   # 6:33 .. 5:57/km
    INTERVAL_LAPS = [(800, 3.5 * 60), (150, 90), (800, 3.5 * 60), (150, 90), (800, 3.4 * 60)]

    def _db(self, tmp_path, runs):
        import sqlite3
        path = tmp_path / 'garmin.db'
        c = sqlite3.connect(path)
        c.executescript('''
            CREATE TABLE activity (activity_id INTEGER, activity_name TEXT, activity_type TEXT,
                distance_meters REAL, duration_seconds REAL, average_hr REAL, max_hr REAL,
                average_speed REAL, avg_cadence REAL, aerobic_training_effect REAL,
                anaerobic_training_effect REAL, start_time_local TEXT);
            CREATE TABLE activity_splits (activity_id INTEGER, split_number INTEGER,
                distance_meters REAL, duration_seconds REAL, average_hr REAL, max_hr REAL,
                avg_cadence REAL, average_speed REAL, normalized_power REAL, avg_respiration_rate REAL);
        ''')
        for aid, when, laps in runs:
            dist, secs = sum(d for d, _ in laps), sum(t for _, t in laps)
            c.execute('INSERT INTO activity VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                      (aid, 'Run', 'running', dist, secs, 135, 150, dist / secs, 170, 2.5, 0.1, when))
            for n, (d, t) in enumerate(laps, 1):
                c.execute('INSERT INTO activity_splits VALUES (?,?,?,?,?,?,?,?,?,?)',
                          (aid, n, d, t, 135, 150, 170, d / t, None, None))
        c.commit()
        c.close()
        return path

    def test_lone_uneven_easy_run_matches_the_easy_session(self, tmp_path):
        assert _has_interval_pattern([{'dist_m': d, 'pace': _fmt_pace(d / t)} for d, t in self.UNEVEN_EASY_LAPS])
        path = self._db(tmp_path, [(1, '2026-10-07 07:30:00', self.UNEVEN_EASY_LAPS)])
        activity = _fetch_activity_from_garmin_db(path, date='2026-10-07', workout_type='easy')
        assert activity and activity['activity_id'] == 1

    def test_with_two_runs_easy_still_skips_the_interval_session(self, tmp_path):
        # Newest first is the interval session; the easy slot takes the steady run
        path = self._db(tmp_path, [(1, '2026-10-07 07:30:00', [(1000, 6.1 * 60)] * 5),
                                   (2, '2026-10-07 18:00:00', self.INTERVAL_LAPS)])
        activity = _fetch_activity_from_garmin_db(path, date='2026-10-07', workout_type='easy')
        assert activity['activity_id'] == 1

    def test_intervals_still_need_an_interval_pattern(self, tmp_path):
        path = self._db(tmp_path, [(1, '2026-10-07 07:30:00', [(1000, 6.1 * 60)] * 5)])
        assert _fetch_activity_from_garmin_db(path, date='2026-10-07', workout_type='intervals') is None


class TestNeighbouringDayFallback:
    """The ±1-day fallback took Friday's run for Saturday's long run on the
    Saturday morning, before it had been run, because Friday's slot was
    cross-train and nothing else had claimed the run."""

    def _setup(self, db_session, tmp_path, monkeypatch, runs, workouts):
        from models import TrainingPlan, TrainingWorkout
        today = datetime.now().date()
        monday = today - timedelta(days=today.weekday() + 7)
        db_session.add(TrainingPlan(
            id='plan_test', user_id='user_test', name='Test Plan',
            start_date=datetime(monday.year, monday.month, monday.day),
            total_weeks=2, status='active',
        ))
        for w in workouts:
            db_session.add(TrainingWorkout(plan_id='plan_test', description='', **w))
        db_session.commit()

        monkeypatch.setenv('DATA_DIR', str(tmp_path))
        garmin_db_dir = tmp_path / 'garmin' / 'user@example.com'
        garmin_db_dir.mkdir(parents=True)
        built = TestEasyRunMatching()._db(tmp_path, runs)
        built.rename(garmin_db_dir / 'garmin.db')

        import llm_client
        monkeypatch.setattr(wfg, '_generate_feedback', lambda *a: 'stub feedback')
        monkeypatch.setattr(llm_client, 'get_llm_client', lambda: object())


    def test_todays_session_does_not_take_yesterdays_run(self, db_session, tmp_path, monkeypatch):
        from models import TrainingWorkout
        today = datetime.now().date()
        yesterday = today - timedelta(days=1)
        self._setup(db_session, tmp_path, monkeypatch,
                    runs=[(1, f'{yesterday} 13:00:00', [(1000, 6.8 * 60)] * 6)],
                    workouts=[dict(id='long', week_number=2, day_of_week=today.weekday(),
                                   workout_type='long', distance_km=10.0)])

        summary = generate_feedback_for_user(_FakeUser('user_test'), object(), db_session)

        assert summary['matched'] == 0
        assert not db_session.get(TrainingWorkout, 'long').completed

    def test_a_past_session_still_takes_a_neighbouring_days_run(self, db_session, tmp_path, monkeypatch):
        from models import TrainingWorkout
        self._setup(db_session, tmp_path, monkeypatch,
                             runs=[(1, f'{monday_of_last_week() + timedelta(days=4)} 13:00:00',
                                    [(1000, 6.8 * 60)] * 6)],
                             workouts=[dict(id='long', week_number=1, day_of_week=5,
                                            workout_type='long', distance_km=10.0)])

        generate_feedback_for_user(_FakeUser('user_test'), object(), db_session)

        assert db_session.get(TrainingWorkout, 'long').actual_activity_id == '1'

    def test_a_run_linked_to_another_session_is_not_taken(self, db_session, tmp_path, monkeypatch):
        from models import TrainingWorkout
        friday = monday_of_last_week() + timedelta(days=4)
        self._setup(db_session, tmp_path, monkeypatch,
                    runs=[(1, f'{friday} 13:00:00', [(1000, 6.8 * 60)] * 6)],
                    workouts=[dict(id='fri', week_number=1, day_of_week=4, workout_type='easy',
                                   distance_km=6.0, completed=True, actual_activity_id='1',
                                   workout_feedback='done'),
                              dict(id='long', week_number=1, day_of_week=5,
                                   workout_type='long', distance_km=10.0)])

        generate_feedback_for_user(_FakeUser('user_test'), object(), db_session)

        assert not db_session.get(TrainingWorkout, 'long').completed


def monday_of_last_week():
    today = datetime.now().date()
    return today - timedelta(days=today.weekday() + 7)
