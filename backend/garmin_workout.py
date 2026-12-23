"""Translate TrainingWorkout to Garmin Connect workout format and push it.

Workouts carry a ``structured_steps`` payload written by the plan generator at
creation time — a canonical, provider-neutral step list (see ``normalize_steps``)
that is the single source of truth for what reaches the watch. Turning that into
Garmin's DTO is mechanical mapping, so the watch matches the plan exactly.

Workouts created before that column existed fall back to ``_legacy_steps``, which
reconstructs the same canonical list by regex-parsing the free-text description.
That path is approximate — it is the reason this column exists — and is kept only
as a safety net for old rows and for a generation that comes back malformed.
"""
import re
import datetime
import logging

log = logging.getLogger(__name__)

WORKOUT_NAMES = {
    'easy':      'CoachMyData - Easy Run',
    'long':      'CoachMyData - Long Run',
    'tempo':     'CoachMyData - Tempo Run',
    'intervals': 'CoachMyData - Intervals',
}

# The app's earlier names. Sending a workout replaces the athlete's previous one
# of the same type in Garmin Connect, under either name
NAME_PREFIX = 'CoachMyData - '
OLD_NAME_PREFIXES = ('Coach Insights - ',)


def names_to_replace(name):
    """The workout's name, plus what it was called under the app's old names."""
    names = {name}
    if name.startswith(NAME_PREFIX):
        rest = name[len(NAME_PREFIX):]
        names.update(old + rest for old in OLD_NAME_PREFIXES)
    return names

SPORT_RUNNING  = {"sportTypeId": 1, "sportTypeKey": "running"}
# Garmin uses workoutTargetTypeId/Key (not targetTypeId/Key) in the step payload
NO_TARGET   = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target"}
PACE_TARGET = {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone"}
END_DISTANCE   = {"conditionTypeId": 3, "conditionTypeKey": "distance"}
END_TIME       = {"conditionTypeId": 2, "conditionTypeKey": "time"}
END_ITERATIONS = {"conditionTypeId": 7, "conditionTypeKey": "iterations"}  # 7, not 6

# stepTypeId mapping
STEP_WARMUP   = {"stepTypeId": 1, "stepTypeKey": "warmup"}
STEP_COOLDOWN = {"stepTypeId": 2, "stepTypeKey": "cooldown"}
STEP_INTERVAL = {"stepTypeId": 3, "stepTypeKey": "interval"}
STEP_RECOVERY = {"stepTypeId": 4, "stepTypeKey": "recovery"}
STEP_REST     = {"stepTypeId": 5, "stepTypeKey": "rest"}
STEP_REPEAT   = {"stepTypeId": 6, "stepTypeKey": "repeat"}

# Canonical step type → Garmin stepType, plus the aliases an LLM plausibly emits.
STEP_TYPE_MAP = {
    'warmup':   STEP_WARMUP,
    'cooldown': STEP_COOLDOWN,
    'interval': STEP_INTERVAL,
    'run':      STEP_INTERVAL,
    'active':   STEP_INTERVAL,
    'recovery': STEP_RECOVERY,
    'rest':     STEP_REST,
}
# Step types whose trailing occurrence in a repeat can be skipped on the last rep
_RESTLIKE = ('recovery', 'rest')

# Sanity bounds — outside these it is a generation error, not a workout
MIN_STEP_DISTANCE_M = 50
MAX_STEP_DISTANCE_M = 100_000
MIN_STEP_DURATION_S = 5
MAX_STEP_DURATION_S = 6 * 3600
MAX_REPS = 99
MAX_REPEAT_DEPTH = 2

# Required embedded objects on every executable step (null-keyed but required)
_EQUIPMENT_TYPE = {"equipmentTypeId": 0, "equipmentTypeKey": None}
_STROKE_TYPE    = {"strokeTypeId": 0, "strokeTypeKey": None}
_PREF_UNIT_KM   = {"factor": 100000, "unitId": 2, "unitKey": "kilometer"}


def _pace_to_ms(pace_str):
    """'5:30' → m/s (1000 / total_seconds)."""
    pace_str = pace_str.strip()
    if ':' not in pace_str:
        return None
    mins, secs = pace_str.split(':', 1)
    total = int(mins) * 60 + int(secs)
    return round(1000 / total, 4) if total > 0 else None


def parse_pace(pace_str):
    """Parse '5:30/km' or '5:00-5:30/km' → (faster_ms, slower_ms) or None.

    Garmin displays targetValueOne first, so faster speed (lower pace time) goes first.
    """
    if not pace_str:
        return None
    # Remove /km suffix and any trailing content, also clean spaces around /
    clean = re.sub(r'\s*[/\s]*km.*$', '', pace_str.strip())
    if '-' in clean:
        parts = clean.split('-', 1)
        a = _pace_to_ms(parts[0])
        b = _pace_to_ms(parts[1])
        if a and b:
            # targetValueOne displayed first; faster speed (lower pace time) goes first
            return (max(a, b), min(a, b))
    else:
        ms = _pace_to_ms(clean)
        if ms:
            # ±3% tolerance; faster end first
            return (round(ms * 1.03, 4), round(ms * 0.97, 4))
    return None


def _parse_tempo_distances(description, dist_m):
    """Extract warmup/cooldown metres from the AI-generated description.

    Looks for patterns like "Warm-up: 2 km" and "Cool-down: 1.5 km".
    Falls back to sensible defaults if not found.
    """
    desc = (description or '').lower()
    warmup_m = cooldown_m = None

    m = re.search(r'warm[\-\s]?up[^.]*?(\d+(?:\.\d+)?)\s*km', desc)
    if m:
        warmup_m = int(float(m.group(1)) * 1000)

    m = re.search(r'cool[\-\s]?down[^.]*?(\d+(?:\.\d+)?)\s*km', desc)
    if m:
        cooldown_m = int(float(m.group(1)) * 1000)

    warmup_m   = warmup_m   or 1500
    cooldown_m = cooldown_m or 1000
    main_m = max(dist_m - warmup_m - cooldown_m, 1000)
    return warmup_m, main_m, cooldown_m


def _parse_rest_secs(rest_str):
    """Parse '90s', '2min', '2:00', or bare int → seconds."""
    if not rest_str:
        return 90
    s = str(rest_str).strip().lower()
    if s.endswith('s'):
        return int(s[:-1])
    if 'min' in s:
        return int(float(s.replace('min', '').strip()) * 60)
    if ':' in s:
        p = s.split(':')
        return int(p[0]) * 60 + int(p[1])
    try:
        return int(s)
    except ValueError:
        return 90


def _parse_interval_workout(description):
    """Extract reps, distance, recovery, warmup, and cooldown from description.

    Example: '6 x 800m at 4:00-4:12/km with 90s jog recovery'
    with optional: 'Warm-up: 2 km easy...  Cool-down: 1.5 km easy...'

    Returns dict with 'reps', 'distance', 'rest', 'warmup_m', 'cooldown_m' keys.
    Defaults: 4x800, 90s recovery, 1500m warmup, 1000m cooldown.
    """
    if not description:
        return {}

    desc = description.lower()
    result = {}

    # Match patterns like "6 x 800m", "6x 800m", "6 x 800", "6x800", "5x1km"
    # Look for number x number, optionally followed by m/km
    m = re.search(r'(\d+)\s*x\s*([\d.]+)\s*(?:(km)|m)?', desc)
    if m:
        result['reps'] = int(m.group(1))
        # Convert km to meters if specified
        dist_str = m.group(2)
        is_km = m.group(3) is not None
        if is_km:
            result['distance'] = int(float(dist_str) * 1000)
        else:
            result['distance'] = int(float(dist_str))

    # Match recovery patterns like "90s jog", "2min recovery", "400m jog", "with 2 min jog between"
    # Look for patterns after "with", "recovery", "between" keywords to avoid matching reps
    m = re.search(r'(?:with|between|recovery)[\s:]*(\d+)\s*(min|s|sec|m)?\s*(?:jog|recovery|rest)?', desc)
    if m:
        val_str = m.group(1)
        unit = m.group(2) or 's'  # Default to seconds if no unit
        if unit == 'm' and 'min' not in m.group(0):
            # Distance-based recovery (e.g. "400m")
            result['rest'] = f"{val_str}m"
        elif unit == 'min' or 'min' in m.group(0):
            result['rest'] = f"{val_str}min"
        elif unit == 'sec':
            result['rest'] = f"{val_str}s"
        else:
            # Default to seconds (s)
            result['rest'] = f"{val_str}s"

    # Match warmup like "Warm-up: 2 km", "warmup 2km", etc.
    m = re.search(r'warm[\-\s]?up[^.]*?(\d+(?:\.\d+)?)\s*km', desc)
    if m:
        result['warmup_m'] = int(float(m.group(1)) * 1000)

    # Match cooldown like "Cool-down: 1.5 km", "cooldown 1km", etc.
    m = re.search(r'cool[\-\s]?down[^.]*?(\d+(?:\.\d+)?)\s*km', desc)
    if m:
        result['cooldown_m'] = int(float(m.group(1)) * 1000)

    return result


# ── Canonical step schema ────────────────────────────────────────────
#
# What the plan generator stores and what this module translates. Two shapes:
#
#   {"type": "warmup|interval|recovery|cooldown|rest",
#    "distance_m": int | "duration_s": int,   # exactly one
#    "pace": "4:00-4:12/km" | None,           # None → no target on the watch
#    "notes": str | None}                     # shown as the step note
#
#   {"type": "repeat", "reps": int, "steps": [ ...nested canonical steps... ]}


def _coerce_int(value, scale=1):
    """Round a JSON number (or numeric string) to int, or None if it isn't one."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value) * scale))
    except (TypeError, ValueError):
        return None


def _step_end(raw):
    """Resolve a step's end condition to ('distance_m'|'duration_s', value).

    Distance wins when both are given: a Garmin step has exactly one end
    condition, and a prescribed rep distance is the more specific instruction.
    Returns None when neither is present or the value is out of sane bounds.
    """
    distance_m = _coerce_int(raw.get('distance_m'))
    if distance_m is None:
        distance_m = _coerce_int(raw.get('distance_km'), scale=1000)
    if distance_m is not None:
        if MIN_STEP_DISTANCE_M <= distance_m <= MAX_STEP_DISTANCE_M:
            return 'distance_m', distance_m
        return None

    duration_s = _coerce_int(raw.get('duration_s'))
    if duration_s is None:
        duration_s = _coerce_int(raw.get('duration_min'), scale=60)
    if duration_s is not None and MIN_STEP_DURATION_S <= duration_s <= MAX_STEP_DURATION_S:
        return 'duration_s', duration_s
    return None


def _normalize_step(raw, depth):
    """Normalize one step dict, or return None if it can't be trusted."""
    if not isinstance(raw, dict):
        return None

    kind = str(raw.get('type') or '').strip().lower().replace('-', '').replace('_', '')

    if kind in ('repeat', 'repeatgroup'):
        if depth >= MAX_REPEAT_DEPTH:
            return None  # deeper than Garmin's UI renders sensibly
        reps = _coerce_int(raw.get('reps') or raw.get('iterations')
                           or raw.get('numberOfIterations'))
        children = normalize_steps(raw.get('steps'), _depth=depth + 1)
        if not reps or not 1 <= reps <= MAX_REPS or not children:
            return None
        return {'type': 'repeat', 'reps': reps, 'steps': children}

    if kind not in STEP_TYPE_MAP:
        return None
    end = _step_end(raw)
    if end is None:
        return None

    step = {'type': kind, end[0]: end[1]}

    # Keep the pace only if it actually parses — an unusable target string
    # costs the step its target, it does not sink the whole workout.
    pace = raw.get('pace') or raw.get('target_pace')
    step['pace'] = pace if pace and parse_pace(pace) else None

    notes = raw.get('notes') or raw.get('description')
    step['notes'] = (str(notes).strip() or None) if notes else None
    return step


def normalize_steps(raw, _depth=0):
    """Validate an LLM-authored step list into the canonical schema.

    Accepts either ``[...]`` or ``{"steps": [...]}``. All-or-nothing: one
    unusable step invalidates the list, so callers fall back to the legacy
    description parser rather than pushing a half-right workout to the watch.
    """
    if isinstance(raw, dict):
        raw = raw.get('steps')
    if not isinstance(raw, list) or not raw:
        return None

    normalized = []
    for item in raw:
        step = _normalize_step(item, _depth)
        if step is None:
            return None
        normalized.append(step)
    return normalized


def steps_distance_m(steps):
    """Total prescribed distance in metres, counting repeats. Time-based steps
    contribute nothing, so this is a lower bound for any workout using them."""
    total = 0
    for step in steps or []:
        if step['type'] == 'repeat':
            total += step['reps'] * steps_distance_m(step['steps'])
        else:
            total += step.get('distance_m') or 0
    return total


def describe_steps(steps, _indent=''):
    """One line per step — for logs, and for eyeballing what the watch will get."""
    lines = []
    for step in steps or []:
        if step['type'] == 'repeat':
            lines.append(f"{_indent}{step['reps']}x:")
            lines.extend(describe_steps(step['steps'], _indent + '  '))
            continue
        amount = (f"{step['distance_m']}m" if step.get('distance_m')
                  else f"{step['duration_s']}s")
        target = f" @ {step['pace']}" if step.get('pace') else ''
        lines.append(f"{_indent}{step['type']} {amount}{target}")
    return lines


# ── Legacy fallback: rebuild canonical steps from free text ───────────


def _legacy_recovery_step(rest_str):
    """A recovery step from '90s' / '2min' / '400m'. Distance recoveries stay
    distance-based — collapsing them onto a default 90s, which is what
    _parse_rest_secs does with '400m', silently rewrites the session."""
    s = str(rest_str or '').strip().lower()
    m = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(m|km)', s)
    if m:
        metres = int(float(m.group(1)) * (1000 if m.group(2) == 'km' else 1))
        if MIN_STEP_DISTANCE_M <= metres <= MAX_STEP_DISTANCE_M:
            return {'type': 'recovery', 'distance_m': metres, 'pace': None, 'notes': None}
    return {'type': 'recovery', 'duration_s': _parse_rest_secs(rest_str),
            'pace': None, 'notes': None}


def _legacy_steps(workout):
    """Reconstruct canonical steps for a workout that predates structured_steps."""
    wtype  = workout.workout_type
    pace   = workout.target_pace
    dist_m = int((workout.distance_km or 5) * 1000)

    if wtype in ('easy', 'long'):
        return [{'type': 'interval', 'distance_m': dist_m, 'pace': pace, 'notes': None}]

    if wtype == 'tempo':
        warmup_m, main_m, cooldown_m = _parse_tempo_distances(workout.description, dist_m)
        return [
            {'type': 'warmup',   'distance_m': warmup_m,   'pace': None, 'notes': None},
            {'type': 'interval', 'distance_m': main_m,     'pace': pace, 'notes': None},
            {'type': 'cooldown', 'distance_m': cooldown_m, 'pace': None, 'notes': None},
        ]

    if wtype == 'intervals':
        # Description first — it is what the athlete reads, so it wins over the
        # older `intervals` column when the two disagree.
        ivl = _parse_interval_workout(workout.description) if workout.description else {}
        if not ivl:
            ivl = workout.intervals or {}
        return [
            {'type': 'warmup', 'distance_m': int(ivl.get('warmup_m', 1500)),
             'pace': None, 'notes': None},
            {'type': 'repeat', 'reps': int(ivl.get('reps', 4)), 'steps': [
                {'type': 'interval', 'distance_m': int(ivl.get('distance', 800)),
                 'pace': ivl.get('pace') or pace, 'notes': None},
                _legacy_recovery_step(ivl.get('rest', '90s')),
            ]},
            {'type': 'cooldown', 'distance_m': int(ivl.get('cooldown_m', 1000)),
             'pace': None, 'notes': None},
        ]

    return None


def workout_steps(workout):
    """Canonical steps for a workout: the stored structured payload when present
    and valid, otherwise reconstructed from the description."""
    stored_raw = getattr(workout, 'structured_steps', None)
    stored = normalize_steps(stored_raw)
    if stored:
        return stored
    if stored_raw:
        log.warning("structured_steps unusable for workout %s (%s) — falling back "
                    "to description parsing", getattr(workout, 'id', '?'),
                    workout.workout_type)
    return _legacy_steps(workout)


# ── Canonical steps → Garmin DTO ──────────────────────────────────────


def _exec_step(order, step_type, end_condition, end_value, pace=None,
               child_step_id=None, description=""):
    is_distance = end_condition.get("conditionTypeKey") == "distance"
    step = {
        "type": "ExecutableStepDTO",
        "stepOrder": order,
        "stepType": step_type,
        "childStepId": child_step_id,
        "description": description,
        "endCondition": end_condition,
        "endConditionValue": end_value,
        # Only include preferredEndConditionUnit for distance-based steps
        "preferredEndConditionUnit": _PREF_UNIT_KM if is_distance else None,
        "targetType": PACE_TARGET if pace else NO_TARGET,
        "targetValueOne": pace[0] if pace else None,
        "targetValueTwo": pace[1] if pace else 0,
        "equipmentType": _EQUIPMENT_TYPE,
        "strokeType": _STROKE_TYPE,
    }
    return step


class _OrderCounter:
    """Garmin numbers stepOrder sequentially across the whole segment, counting
    repeat groups and their children in one run — not per nesting level.
    Restarting the count inside a group produced duplicate stepOrder values."""

    def __init__(self):
        self.step = 0
        self.child_group = 0

    def next_step(self):
        self.step += 1
        return self.step

    def next_child_group(self):
        self.child_group += 1
        return self.child_group


def _garmin_steps(steps, counter, child_step_id=None):
    out = []
    for step in steps:
        order = counter.next_step()

        if step['type'] == 'repeat':
            group_id = counter.next_child_group()
            children = step['steps']
            out.append({
                "type": "RepeatGroupDTO",
                "stepOrder": order,
                "stepType": STEP_REPEAT,
                "childStepId": child_step_id,
                "endCondition": END_ITERATIONS,
                "endConditionValue": step['reps'],
                "numberOfIterations": step['reps'],
                # Only meaningful when the group actually ends on a rest step
                "skipLastRestStep": children[-1]['type'] in _RESTLIKE,
                "smartRepeat": False,
                "workoutSteps": _garmin_steps(children, counter, child_step_id=group_id),
            })
            continue

        if step.get('distance_m'):
            end_condition, end_value = END_DISTANCE, step['distance_m']
        else:
            end_condition, end_value = END_TIME, step['duration_s']

        out.append(_exec_step(
            order,
            STEP_TYPE_MAP[step['type']],
            end_condition,
            end_value,
            parse_pace(step.get('pace')),
            child_step_id=child_step_id,
            description=step.get('notes') or "",
        ))
    return out


def build_payload(workout):
    """Build Garmin Connect workout payload from a TrainingWorkout instance.

    Returns None for rest days (nothing to push).
    """
    name = WORKOUT_NAMES.get(workout.workout_type)
    if not name:
        return None  # rest or unknown type

    steps = workout_steps(workout)
    if not steps:
        return None

    return {
        "workoutName": name,
        "sportType": SPORT_RUNNING,
        "workoutSegments": [{
            "segmentOrder": 1,
            "sportType": SPORT_RUNNING,
            "workoutSteps": _garmin_steps(steps, _OrderCounter()),
        }],
    }



# ── Strength workouts (optional sessions) ───────────────────────────────

STRENGTH_WORKOUT_NAME = 'CoachMyData - Strength'


def build_strength_payload(session):
    """Garmin strength workout for an OptionalSession, using garminconnect's
    own strength step builders so the DTO matches what Connect's editor makes.

    Each exercise becomes an "N sets" repeat block: reps (or a timed hold for
    planks and the like), then a rest. Exercises without a Garmin catalog match
    can't be represented as steps; they're listed in the description instead.
    Returns None when nothing can go to the watch.
    """
    from garminconnect.workout import (
        ConditionType, ExecutableStep, StrengthWorkout, WorkoutSegment,
        create_repeat_group, create_strength_exercise_step, create_strength_rest_step,
    )

    steps, order, off_watch = [], 1, []
    for ex in session.exercises or []:
        if not ex.get('garmin_category'):
            off_watch.append(ex.get('name'))
            continue
        if ex.get('reps'):
            work = create_strength_exercise_step(
                ex['garmin_category'], order + 1, int(ex['reps']),
                exercise_name=ex.get('garmin_exercise') or '', weight_kg=ex.get('load_kg'))
        elif ex.get('seconds'):
            # Timed hold: the same exercise step, ending on time instead of reps
            work = create_strength_exercise_step(
                ex['garmin_category'], order + 1, 1, exercise_name=ex.get('garmin_exercise') or '')
            work = ExecutableStep(**{**work.model_dump(exclude_none=True),
                                     'endCondition': {'conditionTypeId': ConditionType.TIME,
                                                      'conditionTypeKey': 'time',
                                                      'displayOrder': 2, 'displayable': True},
                                     'endConditionValue': float(ex['seconds'])})
        else:
            off_watch.append(ex.get('name'))
            continue
        if ex.get('note'):
            # How to do a variant Garmin has no name for ("Negatives: lower over 4 s")
            work = ExecutableStep(**{**work.model_dump(exclude_none=True), 'description': ex['note']})
        rest = create_strength_rest_step(float(ex.get('rest_s') or 60), order + 2)
        steps.append(create_repeat_group(max(1, int(ex.get('sets') or 1)), [work, rest], order))
        order += 3

    if not steps:
        return None

    description = session.title or ''
    if off_watch:
        description += ('. ' if description else '') + 'Also: ' + ', '.join(off_watch)
    workout = StrengthWorkout(
        workoutName=STRENGTH_WORKOUT_NAME,
        description=description[:500],
        estimatedDurationInSecs=int((session.minutes or 0) * 60),
        workoutSegments=[WorkoutSegment(
            segmentOrder=1,
            sportType={'sportTypeId': 5, 'sportTypeKey': 'strength_training'},
            workoutSteps=steps,
        )],
    )
    return workout.to_dict()
