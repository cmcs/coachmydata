"""
Generate brief AI feedback notes for completed workouts by comparing
planned workout vs actual Garmin activity.
"""
import ai_usage
import re
import sqlite3
import sys
import traceback
from datetime import datetime, timedelta
from pathlib import Path


def _fmt_pace(speed_ms):
    """Convert m/s to M:SS/km string."""
    if not speed_ms or speed_ms <= 0:
        return None
    s = 1000.0 / speed_ms
    return f"{int(s//60)}:{int(s%60):02d}/km"


def _fmt_duration(seconds):
    """Format seconds as M:SS, or H:MM:SS from an hour up (5999 s was '99:59')."""
    if not seconds:
        return None
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


_RANGE_RE = re.compile(r'^\s*(\d{1,2}:[0-5]\d)\s*(?:-\s*(\d{1,2}:[0-5]\d))?\s*(?:/km)?\s*$')


def _pace_secs(pace_str):
    """Parse 'M:SS' or 'M:SS/km' to seconds per km. Returns None on failure."""
    if not pace_str:
        return None
    try:
        m, s = pace_str.replace('/km', '').strip().split(':')
        return int(m) * 60 + int(s)
    except Exception:
        return None


def _secs_to_pace(total_secs):
    """Format seconds/km back to 'M:SS/km'."""
    m, s = divmod(int(total_secs), 60)
    return f"{m}:{s:02d}/km"


def _parse_target_range(target_pace):
    """Parse a workout's target_pace into (fast_secs, slow_secs) per km.

    Handles plain ranges ('6:15-6:35/km'), single paces ('7:24/km'), and
    ranges with a trailing annotation ('4:00-4:12/km (work laps)',
    '6:15-6:35/km (5:30-5:45/km final 3 km)') by matching only the leading
    M:SS[-M:SS][/km] and ignoring anything in parentheses.

    Free-form targets that mix two paces outside parentheses (e.g.
    '11:00/km easy, 6:00/km intervals') are intentionally NOT parsed —
    guessing at those would mislabel every lap. Returns (None, None) then,
    same as for 'n/a' or missing input.
    """
    if not target_pace or target_pace.strip().lower() == 'n/a':
        return (None, None)
    head = target_pace.split('(')[0]
    m = _RANGE_RE.match(head)
    if not m:
        return (None, None)
    fast = _pace_secs(m.group(1))
    slow = _pace_secs(m.group(2)) if m.group(2) else fast
    if fast is None or slow is None:
        return (None, None)
    return (min(fast, slow), max(fast, slow))


# Laps shorter than this are start/stop stubs, not running segments.
MIN_PACE_LAP_M = 100


def _has_interval_pattern(splits):
    """Detect if splits show interval pattern (alternating fast/slow)."""
    if not splits or len(splits) < 3:
        return False
    # Check for pace variation indicating intervals + recovery
    paces = []
    for s in splits:
        # Skip the few-metre stub laps a run starts or ends with (pressing
        # start/stop): their pace is noise, and one of them alone could push
        # an even easy run past the threshold. Real recovery laps (~150m) stay.
        if (s.get('dist_m') or 0) < MIN_PACE_LAP_M:
            continue
        if s.get('pace'):
            pace_sec = _pace_secs(s['pace'])
            if pace_sec:
                paces.append(pace_sec)
    if len(paces) < 3:
        return False
    # Intervals typically have 30+ seconds/km variation between fast and slow segments
    pace_variance = max(paces) - min(paces)
    return pace_variance > 30


def _has_any_run_on_date(garmin_db_path, date):
    """Check if any running activity exists on the given date."""
    conn = sqlite3.connect(str(garmin_db_path))
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT COUNT(*) FROM activity
            WHERE activity_type LIKE '%running%'
            AND date(start_time_local) = ?
        """, (date,))
        count = cursor.fetchone()[0]
        return count > 0
    finally:
        conn.close()


def _workout_date(plan_start_date, week_number, day_of_week):
    """Calendar date for a workout slot (plan_start = Monday of week 1)."""
    return plan_start_date + timedelta(days=(week_number - 1) * 7 + day_of_week)


def _fetch_activity_from_garmin_db(garmin_db_path, activity_id=None, date=None, workout_type=None,
                                   exclude_ids=()):
    """Fetch activity + splits + running dynamics from Garmin DB.

    Args:
        workout_type: 'intervals', 'tempo', 'easy', 'long', or None
                     If provided, validates activity matches the workout type
        exclude_ids: activity ids (as strings) already linked to other workouts;
                     a date search never returns one of these
    """
    conn = sqlite3.connect(str(garmin_db_path))
    cursor = conn.cursor()
    try:
        if activity_id:
            cursor.execute("""
                SELECT activity_id, activity_name, activity_type,
                       ROUND(distance_meters/1000.0, 2), duration_seconds,
                       average_hr, max_hr, average_speed,
                       avg_cadence, aerobic_training_effect, anaerobic_training_effect
                FROM activity WHERE activity_id = ?
            """, (activity_id,))
        elif date:
            cursor.execute("""
                SELECT activity_id, activity_name, activity_type,
                       ROUND(distance_meters/1000.0, 2), duration_seconds,
                       average_hr, max_hr, average_speed,
                       avg_cadence, aerobic_training_effect, anaerobic_training_effect
                FROM activity
                WHERE activity_type LIKE '%running%'
                AND date(start_time_local) = ?
                ORDER BY start_time_local DESC
            """, (date,))
        else:
            return None

        activities = [r for r in cursor.fetchall() if str(r[0]) not in exclude_ids]
        if not activities:
            return None

        # Try each activity to find one matching the workout type
        for row in activities:
            act_id = row[0]
            activity = {
                'activity_id': act_id,
                'name': row[1],
                'distance_km': row[3],
                'duration': _fmt_duration(row[4]),
                'avg_hr': round(row[5]) if row[5] else None,
                'max_hr': round(row[6]) if row[6] else None,
                'avg_pace': _fmt_pace(row[7]),
                'avg_cadence': round(row[8]) if row[8] else None,
                'aerobic_te': row[9],
                'anaerobic_te': row[10],
            }

            # Fetch lap splits
            cursor.execute("""
                SELECT split_number,
                       ROUND(distance_meters), duration_seconds,
                       average_hr, max_hr, avg_cadence,
                       average_speed, normalized_power, avg_respiration_rate
                FROM activity_splits
                WHERE activity_id = ?
                ORDER BY split_number
            """, (act_id,))
            splits = []
            for s in cursor.fetchall():
                splits.append({
                    'lap': s[0],
                    'dist_m': s[1],
                    'duration': _fmt_duration(s[2]),
                    'avg_hr': round(s[3]) if s[3] else None,
                    'max_hr': round(s[4]) if s[4] else None,
                    'cadence': round(s[5]) if s[5] else None,
                    'pace': _fmt_pace(s[6]),
                    'power': round(s[7]) if s[7] else None,
                    'resp': round(s[8]) if s[8] else None,
                })
            activity['splits'] = splits

            # Validate workout type match if specified
            if workout_type == 'intervals':
                if not _has_interval_pattern(splits):
                    continue  # Skip this activity, try next one
            elif workout_type in ('easy', 'long') and len(activities) > 1:
                # Only a tiebreak between several runs on one day. A lone run
                # is the easy/long session: its lap paces can easily spread past
                # the 30s/km "intervals" line (a slow first km, a hill, a
                # careful recovery jog) without being intervals.
                if _has_interval_pattern(splits):
                    continue  # Skip this activity, it looks like intervals

            # If we get here, this activity matches the criteria
            return activity

        # No activity matched the workout type criteria
        return None
    finally:
        conn.close()


def _rep_distance_m(workout_type, description):
    """Prescribed distance of a single interval rep (e.g. 800 for '6 x
    800m'), parsed from the free-text description. Reuses the same parser
    Send-to-Watch uses to build the Garmin workout, rather than duplicating
    it — see garmin_workout._parse_interval_workout. Returns None for
    non-interval workouts or when no rep structure is found.
    """
    if workout_type != 'intervals' or not description:
        return None
    from garmin_workout import _parse_interval_workout
    return _parse_interval_workout(description).get('distance')


def _is_recovery_lap(lap, rep_distance_m):
    """A lap much shorter than a full rep is a fixed-time recovery jog
    (e.g. ~150m covered in a 90s recovery), not a paced effort. Dividing
    that short distance by the fixed time produces an arithmetically
    correct but meaningless "pace" — this is what previously led feedback
    to wrongly critique recovery-lap pace as if it were a running split
    (e.g. calling a 9:45/km recovery jog "too aggressive").
    """
    return bool(rep_distance_m) and bool(lap.get('dist_m')) and lap['dist_m'] < rep_distance_m * 0.5


def _build_splits_text(splits, target_pace, rep_distance_m=None):
    """
    Format splits compactly, classifying each lap as warmup/work/recovery/cooldown
    based on pace relative to target. Recovery laps (see _is_recovery_lap) are
    shown as distance-in-duration rather than a pace, and never get a [WORK]/
    [easy] label, since their pace figure isn't a meaningful running metric.
    """
    if not splits:
        return ""

    # Parse target pace range to seconds/km for comparison; allow 15s
    # tolerance on the slow end when we have a bound to compare against.
    _, target_slow = _parse_target_range(target_pace)
    if target_slow is not None:
        target_slow += 15

    lines = []
    for lap in splits:
        if _is_recovery_lap(lap, rep_distance_m):
            label = " [RECOVERY — fixed-time jog, pace not meaningful]"
            pace_part = f"{lap['dist_m']}m in {lap['duration'] or '—'}"
        else:
            label = ""
            pace_s = _pace_secs(lap.get('pace'))
            if target_slow is not None and pace_s is not None:
                if pace_s <= target_slow:
                    label = " [WORK]"
                elif pace_s > target_slow + 60:
                    label = " [easy]"
            pace_part = f"{lap['dist_m']}m @ {lap['pace'] or '—'}"

        line = (
            f"  Lap {lap['lap']}: {pace_part}{label}"
            f" | HR {lap['avg_hr'] or '—'}/{lap['max_hr'] or '—'}"
        )
        if lap.get('power'):
            line += f" | {lap['power']}W"
        lines.append(line)

    return '\n'.join(lines)


def _summarise_work_laps(splits, target_pace, rep_distance_m=None):
    """
    Return a dict with avg_pace, pace_range, avg_hr, max_hr for [WORK] laps,
    plus counts. Returns None if no work laps found. Recovery laps (see
    _is_recovery_lap) are excluded even if a GPS glitch made one look
    fast enough to otherwise qualify.
    """
    if not splits:
        return None
    _, target_slow = _parse_target_range(target_pace)
    if target_slow is None:
        return None
    target_slow_s = target_slow + 15

    def is_work(l):
        if _is_recovery_lap(l, rep_distance_m):
            return False
        pace_s = _pace_secs(l.get('pace'))
        return pace_s is not None and pace_s <= target_slow_s

    work = [l for l in splits if is_work(l)]
    if not work:
        return None

    pace_vals = [_pace_secs(l['pace']) for l in work]
    hr_vals = [l['avg_hr'] for l in work if l.get('avg_hr')]
    max_hr_vals = [l['max_hr'] for l in work if l.get('max_hr')]

    return {
        'count': len(work),
        'avg_pace': _secs_to_pace(sum(pace_vals) / len(pace_vals)),
        'fastest': _secs_to_pace(min(pace_vals)),
        'slowest': _secs_to_pace(max(pace_vals)),
        'avg_hr': round(sum(hr_vals)/len(hr_vals)) if hr_vals else None,
        'max_hr': max(max_hr_vals) if max_hr_vals else None,
    }


def _generate_feedback(llm_client, planned, actual):
    """Call LLM with full planned vs actual context — returns a 1-2 sentence note."""
    target_pace = planned.get('target_pace') or ''
    splits = actual.get('splits', [])
    has_target_pace = target_pace and target_pace != 'n/a'
    rep_distance_m = _rep_distance_m(planned.get('workout_type'), planned.get('description'))

    # Pre-compute work interval summary so LLM doesn't mis-read overall avg
    work_summary = _summarise_work_laps(splits, target_pace, rep_distance_m) if has_target_pace else None

    planned_lines = [
        f"Type: {planned['workout_type'].title()}",
        f"Description: {planned['description']}",
    ]
    if planned['distance_km']:
        planned_lines.append(f"Target distance: {planned['distance_km']}km")
    if has_target_pace:
        planned_lines.append(f"Target pace for quality intervals: {target_pace}")
    if rep_distance_m:
        planned_lines.append(
            f"Recovery is a fixed-time jog/walk between reps, not a paced effort — any lap "
            f"under ~{int(rep_distance_m * 0.5)}m is recovery, and its pace figure is just "
            f"(short distance ÷ fixed time), not a measure of effort or fitness."
        )

    actual_lines = [f"Total distance: {actual['distance_km']}km in {actual['duration']}"]

    if work_summary:
        actual_lines.append(
            f"Quality intervals ({work_summary['count']} laps): "
            f"avg {work_summary['avg_pace']}, range {work_summary['fastest']}–{work_summary['slowest']}, "
            f"avg HR {work_summary['avg_hr'] or '—'}, max HR {work_summary['max_hr'] or '—'}bpm"
        )
        # Note: don't show overall avg pace — it includes warmup/cooldown and is misleading
    else:
        actual_lines.append(
            f"Avg pace: {actual['avg_pace'] or '—'} | "
            f"Avg HR: {actual['avg_hr'] or '—'} | Max HR: {actual['max_hr'] or '—'}bpm"
        )

    if actual.get('avg_cadence'):
        actual_lines.append(f"Avg cadence: {actual['avg_cadence']}spm")
    if actual.get('aerobic_te'):
        actual_lines.append(f"Training effect: aerobic {actual['aerobic_te']}, anaerobic {actual['anaerobic_te']}")

    splits_text = _build_splits_text(splits, target_pace, rep_distance_m)
    if splits_text:
        actual_lines.append(f"All laps:\n{splits_text}")

    dyn = actual.get('dynamics', {})
    if dyn.get('gct_ms'):
        actual_lines.append(
            f"Running dynamics: GCT {dyn['gct_ms']}ms, stride {dyn.get('stride_len_cm')}cm, "
            f"vert osc {dyn.get('vert_osc_mm')}mm"
        )

    prompt = (
        "PLANNED WORKOUT:\n" + '\n'.join(planned_lines) + "\n\n"
        "ACTUAL WORKOUT:\n" + '\n'.join(actual_lines) + "\n\n"
        "Write 1-2 sentences of specific coaching feedback, warm in tone, without generic "
        "cheerleading ('Great job!'). Say what went well. Raise a problem only when it matters "
        "for the athlete's training, recovery, injury risk or goal; small deviations and normal "
        "variation aren't problems. If the session went to plan, say so and stop there. "
        "Judge quality intervals by the 'Quality intervals' summary, not overall avg. "
        "Never evaluate or comment on the pace of a lap marked [RECOVERY] — it's a fixed-time "
        "jog/walk, not a paced effort, and its pace number is meaningless. "
        "Be specific with numbers from the data. No greeting, no sign-off."
    )

    messages = [{'role': 'user', 'content': [{'text': prompt}]}]

    try:
        response = llm_client.converse_with_tool_handler(
            messages=messages,
            tools=[],
            tool_handler=lambda n, i: {},
            system_prompt=(
                "You are a supportive, knowledgeable running coach giving quick post-workout "
                "feedback — warm and encouraging in tone, but honest and specific when something "
                "needs work. Not a cheerleader, and not clinical."
            ),
            max_iterations=1,
            max_tokens=180,
            model_id=getattr(llm_client, 'model_lite', None)
        )
        for block in response.get('content', []):
            if 'text' in block:
                return block['text'].strip()
    except Exception as e:
        print(f"LLM feedback error: {e}", file=sys.stderr)

    return None


def generate_feedback_for_user(user, settings, db_session):
    """
    Find completed workouts in the active plan that don't yet have feedback,
    match to Garmin activity, generate and save a coaching note.
    Runs after every sync and can be triggered manually.

    Returns a summary dict: {'matched': int, 'feedback': int, 'errors': [(workout_id, message), ...]}.
    Matching a workout to an activity is committed immediately and independently
    of feedback generation, so one bad workout (unparseable pace, LLM error, ...)
    can never roll back matches already made earlier in this run.
    """
    from models import TrainingPlan, TrainingWorkout
    from llm_client import get_llm_client

    summary = {'matched': 0, 'feedback': 0, 'errors': []}

    from paths import garmin_db_for
    garmin_db_path = garmin_db_for(user.email)
    if not garmin_db_path.exists():
        return summary

    db = db_session

    plan = db.query(TrainingPlan).filter(
        TrainingPlan.user_id == user.id,
        TrainingPlan.status == 'active'
    ).first()

    if not plan or not plan.start_date:
        return summary

    plan_start = plan.start_date.date() if hasattr(plan.start_date, 'date') else plan.start_date
    if isinstance(plan_start, str):
        plan_start = datetime.strptime(plan_start[:10], '%Y-%m-%d').date()

    # Explicitly completed workouts missing feedback
    pending = db.query(TrainingWorkout).filter(
        TrainingWorkout.plan_id == plan.id,
        TrainingWorkout.completed == True,
        TrainingWorkout.workout_type != 'rest',
        TrainingWorkout.workout_feedback == None
    ).all()
    pending = [(w, _workout_date(plan_start, w.week_number, w.day_of_week)) for w in pending]

    # Also check past-due uncompleted workouts (auto-match by date).
    # cross-train is excluded here: the matcher only looks at running
    # activities, so it can never legitimately match cross-train, and
    # letting it fall through to the ±1-day fallback lets it steal a
    # neighbouring day's run instead.
    today = datetime.now().date()
    for w in db.query(TrainingWorkout).filter(
        TrainingWorkout.plan_id == plan.id,
        TrainingWorkout.workout_type.notin_(['rest', 'cross-train']),
        TrainingWorkout.completed == False,
        # A deliberate skip must not be "completed" by a neighbouring day's run
        # via the ±1-day fallback below.
        TrainingWorkout.skipped == False,
        TrainingWorkout.workout_feedback == None
    ).all():
        wd = _workout_date(plan_start, w.week_number, w.day_of_week)
        if wd <= today:
            pending.append((w, wd))

    if not pending:
        return summary

    # A run linked to one session can't also complete another
    claimed = {
        w.actual_activity_id for w in db.query(TrainingWorkout).filter(
            TrainingWorkout.plan_id == plan.id,
            TrainingWorkout.actual_activity_id != None
        )
    }

    llm = get_llm_client()

    for workout, workout_date in pending:
        workout_id = workout.id
        planned = {
            'workout_type': workout.workout_type,
            'distance_km': workout.distance_km,
            'target_pace': workout.target_pace,
            'description': workout.description,
        }

        try:
            activity = None

            # Try to fetch by activity_id if already linked
            if workout.actual_activity_id:
                activity = _fetch_activity_from_garmin_db(
                    garmin_db_path, activity_id=workout.actual_activity_id, workout_type=workout.workout_type
                )

            # Try to find activity by date with workout type matching
            if not activity:
                activity = _fetch_activity_from_garmin_db(
                    garmin_db_path, date=str(workout_date), workout_type=workout.workout_type,
                    exclude_ids=claimed
                )

            # Search ±1 day if current day has no activities at all. Only once
            # the day is over: until then the athlete may still run it, and
            # yesterday's run belongs to yesterday.
            if (not activity and workout_date < today
                    and not _has_any_run_on_date(garmin_db_path, str(workout_date))):
                activity = _fetch_activity_from_garmin_db(
                    garmin_db_path, date=str(workout_date + timedelta(days=1)), workout_type=workout.workout_type,
                    exclude_ids=claimed
                )
                if not activity:
                    activity = _fetch_activity_from_garmin_db(
                        garmin_db_path, date=str(workout_date - timedelta(days=1)), workout_type=workout.workout_type,
                        exclude_ids=claimed
                    )

            if not activity:
                continue

            # Mark complete as soon as activity is matched — don't gate on feedback succeeding
            if not workout.completed:
                workout.completed = True
                workout.completed_at = datetime.utcnow()
                workout.actual_activity_id = str(activity['activity_id'])
                claimed.add(workout.actual_activity_id)
            workout.actual_distance_km = activity.get('distance_km')
            workout.actual_avg_pace    = activity.get('avg_pace')
            workout.actual_avg_hr      = activity.get('avg_hr')
            workout.actual_duration    = activity.get('duration')
            db.commit()
            summary['matched'] += 1
        except Exception as e:
            db.rollback()
            print(f"Workout match error (workout {workout_id}): {e}", file=sys.stderr)
            traceback.print_exc(file=sys.stderr)
            summary['errors'].append((workout_id, f"match: {e}"))
            continue

        try:
            with ai_usage.tagged(ai_usage.WORKOUT_FEEDBACK, user.id, ref_id=workout_id):
                feedback = _generate_feedback(llm, planned, activity)
            if feedback:
                workout.workout_feedback = feedback
                db.commit()
                summary['feedback'] += 1
        except Exception as e:
            db.rollback()
            print(f"Workout feedback error (workout {workout_id}): {e}", file=sys.stderr)
            traceback.print_exc(file=sys.stderr)
            summary['errors'].append((workout_id, f"feedback: {e}"))

    if summary['matched'] or summary['feedback']:
        print(f"Matched {summary['matched']} workout(s), generated feedback for {summary['feedback']}", file=sys.stderr)
    if summary['errors']:
        print(f"Workout feedback generation had {len(summary['errors'])} error(s): {summary['errors']}", file=sys.stderr)

    return summary
