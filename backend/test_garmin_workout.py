"""Test workout description parsing and Garmin payload building."""
import pytest
from garmin_workout import (
    parse_pace, _parse_rest_secs, _parse_interval_workout, _parse_tempo_distances
)


class TestParsePace:
    """Test pace parsing for single values and ranges."""

    def test_single_pace_value(self):
        """Parse single pace like '5:30/km'."""
        result = parse_pace('5:30/km')
        assert result is not None
        assert len(result) == 2
        faster, slower = result
        # Faster pace (lower time) should be in faster_ms
        assert faster > slower

    def test_pace_range(self):
        """Parse pace range like '5:00-5:30/km'."""
        result = parse_pace('5:00-5:30/km')
        assert result is not None
        faster, slower = result
        assert faster > slower

    def test_invalid_pace(self):
        """Return None for invalid pace strings."""
        assert parse_pace(None) is None
        assert parse_pace('') is None
        assert parse_pace('invalid') is None

    def test_pace_with_spaces(self):
        """Handle pace strings with extra spaces."""
        result = parse_pace('  5:30 / km  ')
        assert result is not None


class TestParseRestSecs:
    """Test recovery/rest time parsing."""

    def test_seconds_format(self):
        """Parse rest time in seconds (90s)."""
        assert _parse_rest_secs('90s') == 90
        assert _parse_rest_secs('90') == 90

    def test_minutes_format(self):
        """Parse rest time in minutes (2min)."""
        assert _parse_rest_secs('2min') == 120
        assert _parse_rest_secs('2 min') == 120

    def test_mm_ss_format(self):
        """Parse rest time in MM:SS format (2:00)."""
        assert _parse_rest_secs('2:00') == 120
        assert _parse_rest_secs('0:90') == 90

    def test_default_rest(self):
        """Default to 90s if parsing fails."""
        assert _parse_rest_secs(None) == 90
        assert _parse_rest_secs('') == 90
        assert _parse_rest_secs('invalid') == 90


class TestParseIntervalWorkout:
    """Test interval workout description parsing."""

    def test_bug_1_exact_description(self):
        """Test the exact failing case from Bug 1."""
        desc = (
            "Warm-up: 2 km easy at 6:20/km. "
            "Main set: 2 x 2 km at 4:45-4:55/km with 2 min jog between. "
            "Cool-down: 1.5 km easy at 6:30/km."
        )
        result = _parse_interval_workout(desc)

        assert result.get('reps') == 2, f"Expected 2 reps, got {result.get('reps')}"
        assert result.get('distance') == 2000, f"Expected 2000m distance, got {result.get('distance')}"
        assert result.get('rest') == '2min', f"Expected '2min' recovery, got {result.get('rest')}"
        assert result.get('warmup_m') == 2000, f"Expected 2000m warmup, got {result.get('warmup_m')}"
        assert result.get('cooldown_m') == 1500, f"Expected 1500m cooldown, got {result.get('cooldown_m')}"

    def test_reps_and_distance(self):
        """Parse reps and distance in various formats."""
        # Standard format: 6 x 800m
        result = _parse_interval_workout('6 x 800m')
        assert result['reps'] == 6
        assert result['distance'] == 800

        # No space: 6x800m
        result = _parse_interval_workout('6x800m')
        assert result['reps'] == 6
        assert result['distance'] == 800

        # Kilometers: 5x1km
        result = _parse_interval_workout('5x1km')
        assert result['reps'] == 5
        assert result['distance'] == 1000

        # With decimal: 4 x 1.5 km
        result = _parse_interval_workout('4 x 1.5 km')
        assert result['reps'] == 4
        assert result['distance'] == 1500

    def test_recovery_formats(self):
        """Parse recovery in various formats."""
        # Time-based: "90s jog"
        result = _parse_interval_workout('6 x 800m with 90s jog recovery')
        assert result['rest'] == '90s'

        # Minutes: "2min recovery"
        result = _parse_interval_workout('2 x 2 km with 2 min recovery')
        assert result['rest'] == '2min'

        # Short format: "with 90s"
        result = _parse_interval_workout('5 x 1000 with 90s')
        assert result['rest'] == '90s'

        # "jog between" format
        result = _parse_interval_workout('2 x 2 km with 2 min jog between')
        assert result['rest'] == '2min'

    def test_distance_based_recovery(self):
        """Parse distance-based recovery like '400m jog'."""
        # Note: Distance-based recovery is converted to 'm' (meters notation)
        result = _parse_interval_workout('6 x 800m with 400m jog')
        assert result.get('rest') == '400m'

    def test_warmup_and_cooldown(self):
        """Parse warmup and cooldown distances."""
        desc = "Warm-up: 2 km. Main: 6 x 800. Cool-down: 1.5 km."
        result = _parse_interval_workout(desc)
        assert result.get('warmup_m') == 2000
        assert result.get('cooldown_m') == 1500

        # Alternate format
        desc = "Warmup 1.5km, 5x1km, cooldown 1km"
        result = _parse_interval_workout(desc)
        assert result.get('warmup_m') == 1500
        assert result.get('cooldown_m') == 1000

    def test_empty_description(self):
        """Handle empty or None description."""
        assert _parse_interval_workout(None) == {}
        assert _parse_interval_workout('') == {}
        assert _parse_interval_workout('   ') == {}

    def test_incomplete_parsing(self):
        """Partially parse if some components missing."""
        # Only reps and distance
        result = _parse_interval_workout('6 x 800m')
        assert 'reps' in result
        assert 'distance' in result

        # Only warmup
        result = _parse_interval_workout('Warm-up: 2 km')
        assert 'warmup_m' in result
        assert 'reps' not in result

    def test_various_format_combinations(self):
        """Test real-world variations of descriptions."""
        descriptions = [
            '4 x 1000 at 4:00 with 2min recovery',
            '10 x 400m with 90s rest',
            '3 x (2 x 1km) with 3min',
            'Warm-up 2km easy, Main: 5x800 at 3:45-4:00, cool down 1km',
        ]
        for desc in descriptions:
            result = _parse_interval_workout(desc)
            # Should parse at least something
            assert len(result) > 0, f"Failed to parse: {desc}"


class TestParseTempoDistances:
    """Test tempo workout distance parsing."""

    def test_extract_warmup_cooldown(self):
        """Extract warmup and cooldown from tempo description."""
        desc = "Warm-up: 2 km easy. Main: 5 km at tempo. Cool-down: 1 km easy."
        warmup, main, cooldown = _parse_tempo_distances(desc, 8000)
        assert warmup == 2000
        assert cooldown == 1000
        assert main == 5000

    def test_default_when_not_specified(self):
        """Use defaults when warmup/cooldown not in description."""
        desc = "Run 10 km at tempo pace"
        warmup, main, cooldown = _parse_tempo_distances(desc, 10000)
        assert warmup == 1500  # Default
        assert cooldown == 1000  # Default
        assert main == 7500  # 10000 - 1500 - 1000

    def test_partial_specification(self):
        """Handle when only one of warmup/cooldown specified."""
        desc = "Warm-up: 1.5 km. Then 8 km tempo."
        warmup, main, cooldown = _parse_tempo_distances(desc, 10000)
        assert warmup == 1500
        assert cooldown == 1000  # Default


class TestBuildPayload:
    """Test full Garmin Connect workout payload generation."""

    class MockWorkout:
        """Simple mock TrainingWorkout for testing."""
        def __init__(self, workout_type, description, distance_km=5.0, target_pace=None,
                     intervals=None, structured_steps=None):
            self.workout_type = workout_type
            self.description = description
            self.distance_km = distance_km
            self.target_pace = target_pace
            self.intervals = intervals
            self.structured_steps = structured_steps

    def test_interval_payload_structure(self):
        """Verify interval workout payload has RepeatGroupDTO with correct structure."""
        from garmin_workout import build_payload
        workout = self.MockWorkout(
            'intervals',
            'Warm-up: 2 km easy. Main: 2 x 2 km at 4:45-4:55/km with 2 min jog. Cool-down: 1.5 km.',
            distance_km=7.5,
            target_pace='4:45-4:55/km'
        )
        payload = build_payload(workout)
        assert payload is not None
        assert payload['workoutName'] == 'CoachMyData - Intervals'
        assert len(payload['workoutSegments']) == 1
        steps = payload['workoutSegments'][0]['workoutSteps']
        assert len(steps) == 3  # warmup, repeat group, cooldown

        # Verify repeat group
        repeat_group = steps[1]
        assert repeat_group['type'] == 'RepeatGroupDTO'
        assert repeat_group['numberOfIterations'] == 2
        assert repeat_group['endConditionValue'] == 2
        inner_steps = repeat_group['workoutSteps']
        assert len(inner_steps) == 2  # interval + recovery

        # Verify interval step
        assert inner_steps[0]['stepType']['stepTypeId'] == 3  # STEP_INTERVAL
        assert inner_steps[0]['endConditionValue'] == 2000  # 2 km in meters

        # Verify recovery step
        assert inner_steps[1]['stepType']['stepTypeId'] == 4  # STEP_RECOVERY
        assert inner_steps[1]['endConditionValue'] == 120  # 2 min in seconds

    def test_tempo_payload_structure(self):
        """Verify tempo workout payload structure."""
        from garmin_workout import build_payload
        workout = self.MockWorkout(
            'tempo',
            'Warm-up: 2 km. Main: 5 km at tempo. Cool-down: 1 km.',
            distance_km=8.0,
            target_pace='4:35-4:42/km'
        )
        payload = build_payload(workout)
        assert payload is not None
        steps = payload['workoutSegments'][0]['workoutSteps']
        assert len(steps) == 3  # warmup, tempo, cooldown
        assert steps[0]['stepType']['stepTypeId'] == 1  # warmup
        assert steps[1]['stepType']['stepTypeId'] == 3  # interval (main)
        assert steps[2]['stepType']['stepTypeId'] == 2  # cooldown

    def test_easy_payload_structure(self):
        """Verify easy/long run payload structure."""
        from garmin_workout import build_payload
        workout = self.MockWorkout('easy', 'Easy run', distance_km=10.0, target_pace='6:30/km')
        payload = build_payload(workout)
        assert payload is not None
        steps = payload['workoutSegments'][0]['workoutSteps']
        assert len(steps) == 1
        assert steps[0]['stepType']['stepTypeId'] == 3  # interval (single continuous step)
        assert steps[0]['endConditionValue'] == 10000  # 10 km in meters

    def test_rest_day_returns_none(self):
        """Verify rest days return None."""
        from garmin_workout import build_payload
        workout = self.MockWorkout('rest', 'Complete rest')
        payload = build_payload(workout)
        assert payload is None

    def test_bug_1_exact_description(self):
        """Integration test: exact bug 1 description produces correct payload."""
        from garmin_workout import build_payload
        workout = self.MockWorkout(
            'intervals',
            'Warm-up: 2 km easy at 6:20/km. Main set: 2 x 2 km at 4:45-4:55/km with 2 min jog between. Cool-down: 1.5 km easy at 6:30/km.',
            distance_km=7.5,
            target_pace='4:45-4:55/km'
        )
        payload = build_payload(workout)
        steps = payload['workoutSegments'][0]['workoutSteps']

        # Verify warmup
        assert steps[0]['endConditionValue'] == 2000

        # Verify repeat group: 2 reps, 2km each, 2 min recovery
        repeat_group = steps[1]
        assert repeat_group['numberOfIterations'] == 2
        assert repeat_group['workoutSteps'][0]['endConditionValue'] == 2000
        assert repeat_group['workoutSteps'][1]['endConditionValue'] == 120

        # Verify cooldown
        assert steps[2]['endConditionValue'] == 1500


class TestNormalizeSteps:
    """The validator standing between an LLM's JSON and the athlete's watch."""

    def test_full_interval_session(self):
        from garmin_workout import normalize_steps
        steps = normalize_steps({'steps': [
            {'type': 'warmup', 'distance_m': 2000},
            {'type': 'repeat', 'reps': 6, 'steps': [
                {'type': 'interval', 'distance_m': 800, 'pace': '3:55-4:05/km'},
                {'type': 'recovery', 'duration_s': 90},
            ]},
            {'type': 'cooldown', 'distance_m': 1000},
        ]})
        assert steps is not None
        assert [s['type'] for s in steps] == ['warmup', 'repeat', 'cooldown']
        assert steps[1]['reps'] == 6
        assert steps[1]['steps'][0]['distance_m'] == 800
        assert steps[1]['steps'][1]['duration_s'] == 90

    def test_accepts_bare_list(self):
        from garmin_workout import normalize_steps
        assert normalize_steps([{'type': 'interval', 'distance_m': 5000}]) is not None

    def test_unit_aliases(self):
        """distance_km and duration_min are converted, not rejected."""
        from garmin_workout import normalize_steps
        steps = normalize_steps([
            {'type': 'interval', 'distance_km': 2.5},
            {'type': 'recovery', 'duration_min': 2},
        ])
        assert steps[0]['distance_m'] == 2500
        assert steps[1]['duration_s'] == 120

    def test_distance_wins_when_both_given(self):
        from garmin_workout import normalize_steps
        step = normalize_steps([{'type': 'interval', 'distance_m': 800, 'duration_s': 180}])[0]
        assert step['distance_m'] == 800
        assert 'duration_s' not in step

    def test_rejects_step_with_no_end_condition(self):
        from garmin_workout import normalize_steps
        assert normalize_steps([{'type': 'interval', 'pace': '4:00/km'}]) is None

    def test_rejects_unknown_step_type(self):
        from garmin_workout import normalize_steps
        assert normalize_steps([{'type': 'swim', 'distance_m': 400}]) is None

    def test_rejects_out_of_range_values(self):
        from garmin_workout import normalize_steps
        assert normalize_steps([{'type': 'interval', 'distance_m': 5}]) is None
        assert normalize_steps([{'type': 'interval', 'distance_m': 500_000}]) is None
        assert normalize_steps([{'type': 'recovery', 'duration_s': 1}]) is None

    def test_rejects_bad_repeat(self):
        from garmin_workout import normalize_steps
        assert normalize_steps([{'type': 'repeat', 'reps': 0, 'steps': [
            {'type': 'interval', 'distance_m': 400}]}]) is None
        assert normalize_steps([{'type': 'repeat', 'reps': 4, 'steps': []}]) is None

    def test_one_bad_step_rejects_the_whole_list(self):
        """All-or-nothing: a half-right workout must never reach the watch."""
        from garmin_workout import normalize_steps
        assert normalize_steps([
            {'type': 'warmup', 'distance_m': 2000},
            {'type': 'interval'},  # no end condition
        ]) is None

    def test_unparseable_pace_drops_target_not_workout(self):
        from garmin_workout import normalize_steps
        steps = normalize_steps([{'type': 'interval', 'distance_m': 5000, 'pace': 'brisk'}])
        assert steps is not None
        assert steps[0]['pace'] is None

    def test_nested_repeat_allowed(self):
        """'3 x (2 x 1km)' must survive as structure, not collapse."""
        from garmin_workout import normalize_steps
        steps = normalize_steps([{'type': 'repeat', 'reps': 3, 'steps': [
            {'type': 'repeat', 'reps': 2, 'steps': [
                {'type': 'interval', 'distance_m': 1000},
                {'type': 'recovery', 'duration_s': 60},
            ]},
            {'type': 'recovery', 'duration_s': 180},
        ]}])
        assert steps is not None
        assert steps[0]['steps'][0]['reps'] == 2

    def test_empty_and_garbage(self):
        from garmin_workout import normalize_steps
        assert normalize_steps(None) is None
        assert normalize_steps([]) is None
        assert normalize_steps({'steps': []}) is None
        assert normalize_steps('6 x 800m') is None
        assert normalize_steps(['warmup']) is None


class TestStepsDistance:
    def test_counts_repeats(self):
        from garmin_workout import steps_distance_m, normalize_steps
        steps = normalize_steps([
            {'type': 'warmup', 'distance_m': 2000},
            {'type': 'repeat', 'reps': 6, 'steps': [
                {'type': 'interval', 'distance_m': 800},
                {'type': 'recovery', 'duration_s': 90},
            ]},
            {'type': 'cooldown', 'distance_m': 1000},
        ])
        assert steps_distance_m(steps) == 2000 + 6 * 800 + 1000

    def test_time_based_steps_contribute_nothing(self):
        from garmin_workout import steps_distance_m, normalize_steps
        steps = normalize_steps([{'type': 'interval', 'duration_s': 1200}])
        assert steps_distance_m(steps) == 0


class TestStepOrdering:
    """Garmin numbers stepOrder sequentially across the whole segment."""

    @staticmethod
    def _flatten(steps, out=None):
        out = [] if out is None else out
        for s in steps:
            out.append(s)
            if s['type'] == 'RepeatGroupDTO':
                TestStepOrdering._flatten(s['workoutSteps'], out)
        return out

    def _payload_steps(self, structured):
        from garmin_workout import build_payload
        w = TestBuildPayload.MockWorkout('intervals', 'ignored', structured_steps=structured)
        return build_payload(w)['workoutSegments'][0]['workoutSteps']

    def test_step_order_is_globally_sequential(self):
        steps = self._payload_steps({'steps': [
            {'type': 'warmup', 'distance_m': 2000},
            {'type': 'repeat', 'reps': 6, 'steps': [
                {'type': 'interval', 'distance_m': 800, 'pace': '3:55-4:05/km'},
                {'type': 'recovery', 'duration_s': 90},
            ]},
            {'type': 'cooldown', 'distance_m': 1000},
        ]})
        orders = [s['stepOrder'] for s in self._flatten(steps)]
        assert orders == [1, 2, 3, 4, 5], f"expected one sequential run, got {orders}"

    def test_no_duplicate_step_orders_when_nested(self):
        steps = self._payload_steps({'steps': [
            {'type': 'warmup', 'distance_m': 2000},
            {'type': 'repeat', 'reps': 3, 'steps': [
                {'type': 'repeat', 'reps': 2, 'steps': [
                    {'type': 'interval', 'distance_m': 1000},
                    {'type': 'recovery', 'duration_s': 60},
                ]},
                {'type': 'recovery', 'duration_s': 180},
            ]},
            {'type': 'cooldown', 'distance_m': 1000},
        ]})
        orders = [s['stepOrder'] for s in self._flatten(steps)]
        assert len(orders) == len(set(orders)), f"duplicate stepOrder values: {orders}"
        assert orders == sorted(orders)

    def test_child_step_id_marks_repeat_membership(self):
        steps = self._payload_steps({'steps': [
            {'type': 'warmup', 'distance_m': 2000},
            {'type': 'repeat', 'reps': 6, 'steps': [
                {'type': 'interval', 'distance_m': 800},
                {'type': 'recovery', 'duration_s': 90},
            ]},
            {'type': 'cooldown', 'distance_m': 1000},
        ]})
        assert steps[0]['childStepId'] is None      # top-level warmup
        assert steps[1]['childStepId'] is None      # the group itself
        assert [s['childStepId'] for s in steps[1]['workoutSteps']] == [1, 1]
        assert steps[2]['childStepId'] is None      # top-level cooldown

    def test_skip_last_rest_only_when_group_ends_on_rest(self):
        ends_on_rest = self._payload_steps({'steps': [
            {'type': 'repeat', 'reps': 4, 'steps': [
                {'type': 'interval', 'distance_m': 400},
                {'type': 'recovery', 'duration_s': 60},
            ]},
        ]})
        assert ends_on_rest[0]['skipLastRestStep'] is True

        ends_on_work = self._payload_steps({'steps': [
            {'type': 'repeat', 'reps': 4, 'steps': [
                {'type': 'recovery', 'duration_s': 60},
                {'type': 'interval', 'distance_m': 400},
            ]},
        ]})
        assert ends_on_work[0]['skipLastRestStep'] is False


class TestStructuredSteps:
    """structured_steps is the source of truth; the description is not parsed."""

    def _steps(self, workout):
        from garmin_workout import build_payload
        return build_payload(workout)['workoutSegments'][0]['workoutSteps']

    def test_structured_steps_beat_the_description(self):
        """The description says 4 x 400m; the steps say 6 x 800m. Steps win."""
        w = TestBuildPayload.MockWorkout(
            'intervals',
            '4 x 400m with 60s jog',
            structured_steps={'steps': [
                {'type': 'warmup', 'distance_m': 2000},
                {'type': 'repeat', 'reps': 6, 'steps': [
                    {'type': 'interval', 'distance_m': 800},
                    {'type': 'recovery', 'duration_s': 90},
                ]},
                {'type': 'cooldown', 'distance_m': 1000},
            ]})
        steps = self._steps(w)
        assert steps[1]['numberOfIterations'] == 6
        assert steps[1]['workoutSteps'][0]['endConditionValue'] == 800

    def test_malformed_structured_steps_fall_back_to_description(self):
        """A bad generation degrades to today's behaviour, it does not corrupt."""
        w = TestBuildPayload.MockWorkout(
            'intervals',
            'Warm-up: 2 km. Main: 6 x 800m with 90s jog. Cool-down: 1 km.',
            structured_steps={'steps': [{'type': 'interval'}]},  # no end condition
        )
        steps = self._steps(w)
        assert steps[1]['numberOfIterations'] == 6
        assert steps[1]['workoutSteps'][0]['endConditionValue'] == 800

    def test_distance_based_recovery_survives(self):
        """A 400m jog recovery stays 400m instead of collapsing to 90 seconds."""
        w = TestBuildPayload.MockWorkout(
            'intervals', 'ignored',
            structured_steps={'steps': [
                {'type': 'repeat', 'reps': 6, 'steps': [
                    {'type': 'interval', 'distance_m': 800},
                    {'type': 'recovery', 'distance_m': 400},
                ]},
            ]})
        recovery = self._steps(w)[0]['workoutSteps'][1]
        assert recovery['endCondition']['conditionTypeKey'] == 'distance'
        assert recovery['endConditionValue'] == 400

    def test_time_based_tempo_block(self):
        w = TestBuildPayload.MockWorkout(
            'tempo', 'ignored',
            structured_steps={'steps': [
                {'type': 'warmup', 'distance_m': 2000},
                {'type': 'interval', 'duration_s': 1200, 'pace': '4:35-4:45/km'},
                {'type': 'cooldown', 'distance_m': 1500},
            ]})
        main = self._steps(w)[1]
        assert main['endCondition']['conditionTypeKey'] == 'time'
        assert main['endConditionValue'] == 1200
        assert main['preferredEndConditionUnit'] is None
        assert main['targetType']['workoutTargetTypeKey'] == 'pace.zone'

    def test_step_notes_reach_the_watch(self):
        w = TestBuildPayload.MockWorkout(
            'easy', 'ignored',
            structured_steps={'steps': [
                {'type': 'interval', 'distance_m': 8000, 'notes': 'Keep it conversational'},
            ]})
        assert self._steps(w)[0]['description'] == 'Keep it conversational'

    def test_rest_day_still_returns_none(self):
        from garmin_workout import build_payload
        w = TestBuildPayload.MockWorkout(
            'rest', 'Complete rest',
            structured_steps={'steps': [{'type': 'interval', 'distance_m': 5000}]})
        assert build_payload(w) is None


class TestLegacyRecoveryFix:
    """Distance recoveries used to fall through _parse_rest_secs to a 90s default."""

    def test_distance_recovery_no_longer_becomes_90_seconds(self):
        from garmin_workout import build_payload
        w = TestBuildPayload.MockWorkout(
            'intervals', 'Warm-up: 2 km. 6 x 800m with 400m jog. Cool-down: 1 km.',
            distance_km=9.0)
        recovery = build_payload(w)['workoutSegments'][0]['workoutSteps'][1]['workoutSteps'][1]
        assert recovery['endCondition']['conditionTypeKey'] == 'distance'
        assert recovery['endConditionValue'] == 400

    def test_time_recovery_still_time(self):
        from garmin_workout import build_payload
        w = TestBuildPayload.MockWorkout(
            'intervals', 'Warm-up: 2 km. 6 x 800m with 90s jog. Cool-down: 1 km.',
            distance_km=9.0)
        recovery = build_payload(w)['workoutSegments'][0]['workoutSteps'][1]['workoutSteps'][1]
        assert recovery['endCondition']['conditionTypeKey'] == 'time'
        assert recovery['endConditionValue'] == 90


class TestBug1Roundtrip:
    """The original failing description, through both paths."""

    DESC = ('Warm-up: 2 km easy at 6:20/km. Main set: 2 x 2 km at 4:45-4:55/km '
            'with 2 min jog between. Cool-down: 1.5 km easy at 6:30/km.')

    def _steps(self, **kw):
        from garmin_workout import build_payload
        w = TestBuildPayload.MockWorkout('intervals', self.DESC, distance_km=7.5,
                                         target_pace='4:45-4:55/km', **kw)
        return build_payload(w)['workoutSegments'][0]['workoutSteps']

    def test_legacy_path_still_parses_it(self):
        steps = self._steps()
        assert steps[0]['endConditionValue'] == 2000
        assert steps[1]['numberOfIterations'] == 2
        assert steps[1]['workoutSteps'][0]['endConditionValue'] == 2000
        assert steps[1]['workoutSteps'][1]['endConditionValue'] == 120
        assert steps[2]['endConditionValue'] == 1500

    def test_structured_path_agrees_and_orders_correctly(self):
        steps = self._steps(structured_steps={'steps': [
            {'type': 'warmup', 'distance_m': 2000, 'pace': '6:20/km'},
            {'type': 'repeat', 'reps': 2, 'steps': [
                {'type': 'interval', 'distance_m': 2000, 'pace': '4:45-4:55/km'},
                {'type': 'recovery', 'duration_s': 120},
            ]},
            {'type': 'cooldown', 'distance_m': 1500, 'pace': '6:30/km'},
        ]})
        assert steps[0]['endConditionValue'] == 2000
        assert steps[1]['numberOfIterations'] == 2
        assert steps[1]['workoutSteps'][0]['endConditionValue'] == 2000
        assert steps[1]['workoutSteps'][1]['endConditionValue'] == 120
        assert steps[2]['endConditionValue'] == 1500
        # and unlike the legacy path, the ordering is unambiguous
        assert [steps[0]['stepOrder'], steps[1]['stepOrder'], steps[2]['stepOrder']] == [1, 2, 5]


if __name__ == '__main__':
    pytest.main([__file__, '-v'])


class TestNamesToReplace:
    def test_includes_the_old_app_name(self):
        from garmin_workout import names_to_replace
        assert names_to_replace('CoachMyData - Easy Run') == {
            'CoachMyData - Easy Run', 'Coach Insights - Easy Run'}

    def test_strength_too(self):
        from garmin_workout import names_to_replace, STRENGTH_WORKOUT_NAME
        assert 'Coach Insights - Strength' in names_to_replace(STRENGTH_WORKOUT_NAME)

    def test_other_names_only_match_themselves(self):
        from garmin_workout import names_to_replace
        assert names_to_replace('My own workout') == {'My own workout'}
