"""
Optional daily sessions — short strength, mobility or cross-training work
suggested under the day's workout

The app decides only what kind of extra work the day can take (strength on
easy and rest days, up to a weekly cap; mobility or nothing on hard days).
The coach (one Sonnet call, cached per athlete per day) chooses the actual
session from the athlete's equipment, recent load and logged strength
history, building on what they last lifted. Optional sessions are never part
of the plan and never count as missed.

The athlete ticks off each item as they do it: ticking every item marks the
session done (and counts towards the weekly strength cap) without a Garmin
activity, and brings a short note from the coach on Gemini's free tier.
Ticks, 'Not today' reasons and replaced suggestions are what
`optional_session_history` shows the coach, so it can see what gets skipped.
"""
import ai_usage
import exercise_guide
import json
import logging
import sqlite3
import threading
from datetime import date, datetime, timedelta

import strength
from models import AthleteProfile, OptionalSession, TrainingPlan, TrainingWorkout, primary_sport_for
from paths import garmin_db_for

log = logging.getLogger(__name__)

# Plan sessions that leave room for strength work the same day
EASY_TYPES = {'easy', 'recovery', 'rest', 'cross-train'}
STRENGTH_PER_WEEK = 3            # "2-3 a week": suggest until 3 are logged
MIN_MINUTES, MAX_MINUTES = 15, 45
KINDS = ('strength', 'mobility', 'cross_train', 'none')
# One-tap answers to 'Not today' (the reason is optional)
SKIP_REASONS = {
    'no_time': 'no time',
    'tired': 'too tired',
    'sore': 'sore or a niggle',
    'dislike': "didn't fancy this session",
    'no_kit': 'missing the equipment',
}

# Garmin activity types that complete each kind of session
COMPLETES = {
    'strength': ('strength_training',),
    'mobility': ('yoga', 'pilates', 'mobility', 'flexibility_training', 'breathwork'),
    'cross_train': ('indoor_rowing', 'rowing_v2', 'cycling', 'indoor_cycling', 'virtual_ride',
                    'lap_swimming', 'open_water_swimming', 'elliptical', 'stair_climbing'),
}

# Equipment a catalog exercise needs, from words in its Garmin name/category.
# "gym" covers everything. Unlisted exercises are treated as bodyweight.
NEEDS = (
    ('DUMBBELL', 'dumbbells'),
    ('KETTLEBELL', 'kettlebell'),
    ('BARBELL', 'barbell_rack'),
    ('PULL_UP', 'pull_up_bar'), ('CHIN_UP', 'pull_up_bar'), ('HANGING', 'pull_up_bar'),
    ('BANDED', 'resistance_bands'), ('BAND_', 'resistance_bands'),
    ('LEG_CURL', 'leg_curl_extension'), ('LEG_EXTENSION', 'leg_curl_extension'),
    ('CABLE', 'gym'), ('MACHINE', 'gym'), ('LEG_PRESS', 'gym'), ('LAT_PULLDOWN', 'gym'), ('SMITH', 'gym'),
)

# Generation takes seconds; two requests for the same athlete (two tabs, React
# dev double-mount) must not both call the model. One process serves the app.
_locks = {}
_locks_guard = threading.Lock()


def _lock_for(user_id):
    with _locks_guard:
        return _locks.setdefault(user_id, threading.Lock())


# ── What the day allows ─────────────────────────────────────────────────

def planned_session(db, user_id, day):
    """The active plan's session on `day`, or None"""
    from plan_generator import plan_monday
    plan = (db.query(TrainingPlan)
            .filter(TrainingPlan.user_id == user_id, TrainingPlan.status == 'active')
            .order_by(TrainingPlan.created_at.desc()).first())
    if not plan or not plan.start_date:
        return None
    offset = (day - plan_monday(plan.start_date)).days
    if offset < 0:
        return None
    return (db.query(TrainingWorkout)
            .filter(TrainingWorkout.plan_id == plan.id,
                    TrainingWorkout.week_number == offset // 7 + 1,
                    TrainingWorkout.day_of_week == offset % 7)
            .first())


def allowed_kinds(planned, strength_this_week):
    """Which kinds of optional work the day can take"""
    easy_day = planned is None or bool(planned.skipped) or planned.workout_type in EASY_TYPES
    if not easy_day:
        return ['mobility', 'none']
    kinds = ['mobility', 'cross_train', 'none']
    if strength_this_week < STRENGTH_PER_WEEK:
        kinds.insert(0, 'strength')
    return kinds


def _equipment(db, user_id):
    profile = db.query(AthleteProfile).filter(AthleteProfile.user_id == user_id).first()
    items = (profile.equipment_json if profile else None) or []
    minutes = (profile.optional_session_minutes if profile else None) or 25
    return items, max(MIN_MINUTES, min(int(minutes), MAX_MINUTES))


def strength_goal_for(db, user_id):
    """What the athlete's strength sessions build towards, or None"""
    profile = db.query(AthleteProfile).filter(AthleteProfile.user_id == user_id).first()
    return (profile.strength_goal if profile else None) or None


def missing_equipment(exercise, owned_items):
    """The equipment item an exercise needs that the athlete hasn't listed, or None"""
    if 'gym' in owned_items:
        return None
    key = f"{exercise.get('garmin_category') or ''} {exercise.get('garmin_exercise') or ''} " \
          f"{(exercise.get('name') or '').upper().replace(' ', '_').replace('-', '_')}"
    for word, item in NEEDS:
        if word in key and item not in owned_items:
            return item
    return None


# ── The coach call ──────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an experienced strength and conditioning coach working alongside the athlete's {sport} coach. Each day you may suggest ONE short, optional session to go with their training — or nothing. It is optional and beneficial, never required.

Before deciding, call `athlete_profile` (equipment, primary sport), `recent_load` (the last days' training and recovery markers), `strength_history` (what they actually lifted), `optional_session_history` (which of your recent suggestions they did, partly did, replaced or skipped, and why) and `get_current_week_workouts` (today's and tomorrow's plan). Call all five together in your first turn, then decide from what they return: don't call any of them again.

Rules:
- Choose a kind from the allowed list you are given. Use "none" when recovery markers are poor or the extra work would hurt tomorrow's session.
- strength: sport-specific and injury-preventing for a {sport_focus}. Fit it in {minutes} minutes or less, 4-6 exercises.
- If the athlete has a strength goal (given in the message), every strength session builds towards it: give it at least half the exercises, the rest staying {sport}-specific. Progress towards it with the same one-step rules, through easier versions first (hangs, rows, assisted or negative reps) when the goal is beyond what their history shows they can do.
- Build on the last logged session, one step at a time: one more rep, one more set, or the next weight they own — never more than one of these per exercise. After a gap of 3+ weeks, or for an exercise they have not done, start light. Do not progress when recovery is poor.
- Use ONLY equipment listed in athlete_profile (bodyweight if none). Respect weights given in the equipment notes — never prescribe a load they do not own.
- mobility: 8-15 minutes of stretches/mobility for what today's and recent training loaded.
- cross_train: low-impact aerobic work on listed equipment, only when it clearly helps (e.g. extra aerobic volume without running/rowing load).
- Exercise names MUST be exact Garmin Connect exercise names (e.g. "Dumbbell Floor Press", "Single-leg Romanian Deadlift with Dumbbell", "Side Plank with Leg Lift", "Leg Curl"). Prefer names from the athlete's own history when they fit.
- When the variant you mean has no Garmin name (slow negatives, dead hangs, scapular pull-ups, ring rows, tempo), use the closest Garmin name and say exactly how to do it in "note" (under 80 characters, e.g. "Negatives: step up, lower over 4 s"). Sets and reps are for that variant. Leave "note" null when the name says it all.
- Learn from optional_session_history: if they keep skipping a kind of session or particular exercises, offer something different rather than the same again; no time, go shorter; tired or sore, go lighter or choose mobility; missing kit, use other equipment.
- rationale: one or two sentences on why this helps today, citing their data (e.g. the last load and reps).

Then reply with ONLY this JSON as your message text. It is not a tool: never call a tool to give your answer.
{{"kind": "strength|mobility|cross_train|none",
  "title": "short title",
  "minutes": number,
  "rationale": "...",
  "exercises": [{{"name": "Garmin exercise name", "sets": number, "reps": number or null, "seconds": number or null, "load_kg": number or null, "rest_s": number, "note": "how to do it, or null"}}]}}"""


def _user_message(day, planned, kinds, strength_this_week, known, avoid, goal=None):
    today_plan = (f"{planned.workout_type}: {planned.description}" + (" (skipped)" if planned.skipped else "")
                  if planned else "nothing planned (a rest day)")
    lines = [
        f"Today is {day.strftime('%A %Y-%m-%d')}. Today's plan: {today_plan}.",
        f"Allowed kinds today: {', '.join(kinds)}.",
        f"Strength sessions logged this week (Mon-Sun): {strength_this_week} (aim for 2-3 a week).",
    ]
    if goal:
        lines.append(f"Their strength goal: \"{goal}\".")
    if known:
        lines.append("Exercises from their own history (Garmin names): " + "; ".join(known[:40]) + ".")
    if avoid:
        lines.append(f"They asked for something different from: \"{avoid}\".")
    lines.append("Suggest today's optional session.")
    return "\n".join(lines)


def _parse(content):
    if '```json' in content:
        content = content.split('```json')[1].split('```')[0]
    elif '```' in content:
        content = content.split('```')[1].split('```')[0]
    start, end = content.find('{'), content.rfind('}')
    if start == -1 or end == -1:
        raise ValueError(f"No JSON in suggestion: {content[:200]}")
    return json.loads(content[start:end + 1])


def _clean_exercises(raw):
    """Garmin-resolved exercises with sane numbers; unresolvable names are kept
    for the card but carry no Garmin ids (they go to the watch by description)"""
    out = []
    for ex in raw or []:
        name = (ex.get('name') or '').strip()
        if not name:
            continue
        entry = strength.resolve(name)
        out.append({
            'name': entry['name'] if entry else name,
            'garmin_category': entry['category'] if entry else None,
            'garmin_exercise': entry['exercise'] if entry else None,
            'sets': max(1, min(int(ex.get('sets') or 1), 8)),
            'reps': int(ex['reps']) if ex.get('reps') else None,
            'seconds': int(ex['seconds']) if ex.get('seconds') else None,
            'load_kg': float(ex['load_kg']) if ex.get('load_kg') else None,
            'rest_s': int(ex['rest_s']) if ex.get('rest_s') else 60,
            'note': (ex.get('note') or '').strip()[:120] or None,
        })
    return out


def _ask_coach(user, settings, messages, system_prompt):
    from llm_client import get_llm_client
    from mcp_handler import MCPHandler
    from mcp_tools import GARMIN_MCP_TOOLS
    from plan_handler import PlanToolHandler
    from plan_tools import PLAN_TOOLS

    tools = ([t for t in GARMIN_MCP_TOOLS
              if t['toolSpec']['name'] in ('athlete_profile', 'recent_load', 'strength_history',
                                           'optional_session_history')]
             + [t for t in PLAN_TOOLS if t['toolSpec']['name'] == 'get_current_week_workouts'])
    mcp, plans = MCPHandler(user, settings), PlanToolHandler(user, settings)

    def handler(name, params):
        return plans.execute_tool(name, params) if name == 'get_current_week_workouts' \
            else mcp.execute_tool(name, params)

    llm = get_llm_client()
    with ai_usage.tagged(ai_usage.OPTIONAL_SESSION, user.id):
        response = llm.converse_with_tool_handler(
            messages=messages, tools=tools, tool_handler=handler, system_prompt=system_prompt,
            max_iterations=8, max_tokens=2000,
            # Standard mode (Sonnet) where the provider offers modes
            model_id=getattr(llm, 'chat_modes', {}).get('standard'),
        )
    return ''.join(b['text'] for b in response['content'] if 'text' in b)


def generate(db, user, settings, day, avoid=None):
    """Ask the coach for the day's optional session (not saved)"""
    owned_list, minutes = _equipment(db, user.id)
    owned = {e.get('item') for e in owned_list if isinstance(e, dict)}
    planned = planned_session(db, user.id, day)

    conn = sqlite3.connect(f"file:{garmin_db_for(user.email)}?mode=ro", uri=True)
    try:
        monday = day - timedelta(days=day.weekday())
        strength_this_week = strength_done_between(db, conn, user.id, monday, day)
        known = strength.known_exercises(conn)
    except sqlite3.Error:
        strength_this_week, known = 0, []
    finally:
        conn.close()

    kinds = allowed_kinds(planned, strength_this_week)
    sport = primary_sport_for(db, user.id)
    system_prompt = SYSTEM_PROMPT.format(
        sport=sport, minutes=minutes,
        sport_focus='rower (posterior chain, back and arms, core)' if sport == 'rowing'
        else 'runner (single-leg strength, calves, hips, core)')
    goal = strength_goal_for(db, user.id)
    messages = [{'role': 'user', 'content': [{'text': _user_message(day, planned, kinds, strength_this_week,
                                                                     known, avoid, goal)}]}]

    suggestion = None
    for attempt in range(2):
        suggestion = _parse(_ask_coach(user, settings, messages, system_prompt))
        if suggestion.get('kind') not in kinds:
            problem = f"kind must be one of {', '.join(kinds)}, not {suggestion.get('kind')!r}"
        else:
            suggestion['exercises'] = _clean_exercises(suggestion.get('exercises'))
            gaps = {ex['name']: missing_equipment(ex, owned) for ex in suggestion['exercises']}
            gaps = {k: v for k, v in gaps.items() if v}
            if not gaps:
                break
            problem = 'these need equipment the athlete has not listed: ' + \
                '; '.join(f"{k} ({v})" for k, v in gaps.items())
        if attempt == 0:
            messages = messages + [
                {'role': 'assistant', 'content': [{'text': json.dumps(suggestion)}]},
                {'role': 'user', 'content': [{'text': f"Please fix this and return the JSON again: {problem}."}]},
            ]
    else:
        # Still wrong after a retry: keep what's doable rather than nothing
        if suggestion.get('kind') not in kinds:
            suggestion = {'kind': 'none', 'title': None, 'minutes': 0, 'exercises': [],
                          'rationale': 'No extra session today.'}
        else:
            suggestion['exercises'] = [ex for ex in suggestion['exercises']
                                       if not missing_equipment(ex, owned)]

    return OptionalSession(
        user_id=user.id, date=str(day), kind=suggestion['kind'],
        title=suggestion.get('title'),
        minutes=int(suggestion.get('minutes') or 0) or None,
        rationale=suggestion.get('rationale'),
        exercises=suggestion.get('exercises') or [],
        status='suggested',
    )


# ── Reading, completing, replacing ──────────────────────────────────────

def _current(db, user_id, day):
    return (db.query(OptionalSession)
            .filter(OptionalSession.user_id == user_id, OptionalSession.date == str(day),
                    OptionalSession.status != 'replaced')
            .order_by(OptionalSession.created_at.desc()).first())


def match_completion(db, user, session):
    """Mark the session done if a matching activity was logged that day (also
    links the activity to a session already ticked off, for its logged sets)"""
    types = COMPLETES.get(session.kind)
    if not types or session.activity_id:
        return False
    path = garmin_db_for(user.email)
    if not path.exists():
        return False
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = conn.execute(
            f"SELECT activity_id FROM activity WHERE DATE(start_time_local) = ? "
            f"AND activity_type IN ({','.join('?' * len(types))}) ORDER BY start_time_local DESC LIMIT 1",
            (session.date, *types)).fetchone()
    except sqlite3.Error:
        row = None
    finally:
        conn.close()
    if not row:
        return False
    session.status = 'done'
    session.activity_id = str(row[0])
    return True


def match_completions(db, user, days=3):
    """Sync hook: complete any of the last few days' sessions that were done"""
    since = str(date.today() - timedelta(days=days))
    changed = 0
    for session in (db.query(OptionalSession)
                    .filter(OptionalSession.user_id == user.id, OptionalSession.date >= since,
                            OptionalSession.status.in_(('suggested', 'dismissed', 'done')),
                            OptionalSession.activity_id.is_(None))):
        changed += match_completion(db, user, session)
    if changed:
        db.commit()
    return changed


def suggestion_for(db, user, settings, day=None):
    """Today's optional session: the saved one, or a newly generated one"""
    day = day or date.today()
    existing = _current(db, user.id, day)
    if existing:
        if match_completion(db, user, existing):
            db.commit()
        return existing
    with _lock_for(user.id):
        existing = _current(db, user.id, day)   # another request may have just made it
        if existing:
            return existing
        session = generate(db, user, settings, day)
        db.add(session)
        db.commit()
        exercise_guide.map_new_names(session.exercises)
        return session


def regenerate(db, user, settings, session):
    """'Suggest something else': replace the session with a different one"""
    with _lock_for(user.id):
        session.status = 'replaced'
        db.commit()
        fresh = generate(db, user, settings, date.fromisoformat(session.date), avoid=session.title)
        db.add(fresh)
        db.commit()
        exercise_guide.map_new_names(fresh.exercises)
        return fresh


def replace_today(db, user_id):
    """Drop today's not-yet-done suggestion so the next load makes a fresh one
    (after the strength goal changes). The caller commits."""
    current = _current(db, user_id, date.today())
    if current and current.status in ('suggested', 'dismissed'):
        current.status = 'replaced'


# ── Ticking off, skipping, the coach's note ─────────────────────────────

def all_ticked(session):
    n = len(session.exercises or [])
    return n > 0 and len(set(session.checked or [])) >= n


def set_checked(session, index, checked):
    """Tick or untick one exercise. All ticked marks the session done; unticking
    one undoes that unless a Garmin activity completed it. The caller commits."""
    if not 0 <= index < len(session.exercises or []):
        raise ValueError(f'No exercise {index}')
    ticks = set(session.checked or [])
    (ticks.add if checked else ticks.discard)(index)
    session.checked = sorted(ticks)
    if all_ticked(session):
        session.status = 'done'
        session.skip_reason = None
    elif session.status == 'done' and not session.activity_id:
        session.status = 'suggested'


def dismiss(session, reason=None):
    """'Not today', with an optional reason from SKIP_REASONS. The caller commits."""
    if reason is not None and reason not in SKIP_REASONS:
        raise ValueError(f'Unknown reason {reason!r}')
    session.status = 'dismissed'
    session.skip_reason = reason


def strength_dates(conn, start, end):
    """Days with a strength activity logged on the watch"""
    return {r[0] for r in conn.execute(f"""
        SELECT DISTINCT DATE(a.start_time_local) FROM activity a
        WHERE {strength.STRENGTH_SQL} AND DATE(a.start_time_local) BETWEEN ? AND ?
    """, (str(start), str(end)))}


def strength_done_between(db, conn, user_id, start, end):
    """Strength sessions done between two dates (inclusive): those logged on the
    watch, plus optional strength sessions ticked off on a day with none logged"""
    ticked = {s.date for s in db.query(OptionalSession).filter(
        OptionalSession.user_id == user_id, OptionalSession.kind == 'strength',
        OptionalSession.status == 'done', OptionalSession.date >= str(start),
        OptionalSession.date <= str(end))}
    return strength.sessions_between(conn, start, end) + len(ticked - strength_dates(conn, start, end))


ANALYSIS_PROMPT = """You are the athlete's strength and conditioning coach, working alongside their {sport} coach. They have just ticked off every item of today's optional session. Write a short note (2-3 sentences, under 400 characters, plain text, no greeting, no lists): acknowledge it, point out anything telling in what they logged against what was prescribed or against last time, and how it fits their week of strength work and their strength goal if they have one. Use only the data given; never invent numbers."""


def _analysis_message(db, user, session, view):
    lines = [f"{session.date}: optional {session.kind.replace('_', '-')} session \"{session.title}\" "
             f"(~{session.minutes or '?'} min). Why it was suggested: {session.rationale or '-'}",
             "Prescribed (all ticked off as done):"]
    for ex in view['exercises']:
        amount = f"{ex['reps']}" if ex.get('reps') else f"{ex.get('seconds') or '?'} s"
        line = f"- {ex['name']}: {ex['sets']} x {amount}"
        if ex.get('load_kg'):
            line += f" @ {ex['load_kg']} kg"
        if ex.get('note'):
            line += f" ({ex['note']})"
        if ex.get('last'):
            last = ex['last']
            how = {'watch': 'logged on the watch', 'ticked': 'ticked off, done as prescribed',
                   'chat': 'told to the coach'}.get(last.get('source'), last.get('source'))
            line += f"; last time ({last.get('date')}, {how}): {json.dumps(last.get('sets'))}"
            if last.get('note'):
                line += f" [done as: {last['note']}]"
        lines.append(line)
    if view.get('done_exercises'):
        lines.append("Logged on the watch: " + json.dumps(view['done_exercises']))
    else:
        lines.append("Not logged on the watch (ticked off in the app).")
    if view.get('strength_goal'):
        lines.append(f"Their strength goal: \"{view['strength_goal']}\".")
    if session.kind == 'strength':
        day = date.fromisoformat(session.date)
        try:
            conn = sqlite3.connect(f"file:{garmin_db_for(user.email)}?mode=ro", uri=True)
            try:
                count = strength_done_between(db, conn, user.id, day - timedelta(days=day.weekday()), day)
            finally:
                conn.close()
            lines.append(f"Strength sessions done this week (Mon-Sun), this one included: {count} (aim 2-3).")
        except sqlite3.Error:
            pass
    return "\n".join(lines)


def analyse(db, user, session):
    """The coach's note on a fully ticked-off session, from Gemini's free tier.
    Skipped (returns None) without a GEMINI_API_KEY or when Gemini fails: it
    never falls back to a paid model. Made once per session; the caller commits."""
    import llm_client
    if session.analysis or not all_ticked(session):
        return session.analysis
    free = llm_client.get_free_chat_client()
    if not free:
        return None
    text = _analysis_message(db, user, session, to_dict(db, user, session))
    try:
        with ai_usage.tagged(ai_usage.OPTIONAL_SESSION, user.id, ref_id=session.id, detail='analysis'):
            response = free.converse_with_tool_handler(
                messages=[{'role': 'user', 'content': [{'text': text}]}],
                tools=[], tool_handler=lambda name, params: {'error': 'no tools'},
                system_prompt=ANALYSIS_PROMPT.format(sport=primary_sport_for(db, user.id)),
                max_iterations=1, max_tokens=400)
        note = ''.join(b['text'] for b in response['content'] if 'text' in b).strip()
    except Exception as e:
        log.warning('Optional session analysis failed (%s); skipping it', e)
        return None
    session.analysis = note[:800] or None
    return session.analysis


# ── The coach's view of how suggestions went ────────────────────────────

def _outcome(session, today):
    if session.status in ('replaced', 'dismissed', 'done'):
        return session.status
    if session.checked:
        return 'partly done'
    return 'open (today)' if session.date >= str(today) else 'not done'


def history(db, conn, user_id, days=28, today=None):
    """What became of recent optional sessions, for the coach: each suggestion
    (what was ticked, what was left, why it was skipped), outcomes by kind, and
    strength sessions per week against the 2-3 aim"""
    today = today or date.today()
    since = today - timedelta(days=days - 1)
    rows = (db.query(OptionalSession)
            .filter(OptionalSession.user_id == user_id, OptionalSession.date >= str(since),
                    OptionalSession.date <= str(today), OptionalSession.kind != 'none')
            .order_by(OptionalSession.date.desc(), OptionalSession.created_at.desc()).all())
    sessions, by_kind, reasons = [], {}, {}
    for s in rows:
        exercises, ticks = s.exercises or [], set(s.checked or [])
        outcome = _outcome(s, today)
        entry = {'date': s.date, 'kind': s.kind, 'title': s.title, 'minutes': s.minutes,
                 'outcome': outcome, 'ticked': f'{len(ticks)}/{len(exercises)}'}
        if outcome == 'done':
            entry['completed_by'] = 'watch activity' if s.activity_id else 'ticked off'
        left = [ex.get('name') for i, ex in enumerate(exercises) if i not in ticks]
        if left and outcome not in ('done', 'replaced'):
            entry['not_ticked'] = left
        if s.skip_reason:
            entry['skip_reason'] = SKIP_REASONS.get(s.skip_reason, s.skip_reason)
            reasons[entry['skip_reason']] = reasons.get(entry['skip_reason'], 0) + 1
        if s.analysis:
            entry['coach_note'] = s.analysis
        sessions.append(entry)
        kind_counts = by_kind.setdefault(s.kind, {})
        kind_counts[outcome] = kind_counts.get(outcome, 0) + 1

    monday = today - timedelta(days=today.weekday())
    weeks = []
    try:
        for i in range((days + 6) // 7):
            start = monday - timedelta(weeks=i)
            weeks.append({'week_start': str(start), 'strength_sessions':
                          strength_done_between(db, conn, user_id, start, min(start + timedelta(days=6), today))})
    except sqlite3.Error:
        weeks = []
    return {
        'sessions': sessions,
        'outcomes_by_kind': by_kind,
        'skip_reasons': reasons,
        'strength_per_week': weeks,
        'strength_aim_per_week': '2-3',
        'note': ("Optional sessions suggested under each day's workout, newest first. outcome: done "
                 "(every item ticked off, or a matching watch activity), partly done (some items "
                 "ticked), not done (nothing ticked, day over), dismissed ('Not today', with "
                 "skip_reason if they gave one), replaced (they asked for something else). "
                 "not_ticked lists the exercises left undone. strength_per_week counts watch-logged "
                 "strength sessions plus optional strength sessions ticked off on days with none "
                 "logged; the current week is so far."),
    }


def to_dict(db, user, session):
    """The card's view: each exercise with what was logged for it last time
    (before today), the strength goal, and what was actually logged once done"""
    done_exercises = None
    exercises = [dict(ex) for ex in session.exercises or []]
    path = garmin_db_for(user.email)
    if path.exists():
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            day = date.fromisoformat(session.date)
            if session.status == 'done' and session.kind == 'strength' and session.activity_id:
                match = [s for s in strength.sessions(conn, days=7, today=day)
                         if str(s['activity_id']) == session.activity_id]
                done_exercises = match[0]['exercises'] if match else None
            if session.kind == 'strength' and exercises:
                # Newest first, so the first sighting is the last time; the
                # session's own day doesn't count (that's "done", not "last")
                last = {}
                for s in strength.sessions(conn, days=180, today=day, user_id=user.id, db=db):
                    if s['date'] < session.date:
                        for done_ex in s['exercises']:
                            last.setdefault(strength.name_key(done_ex['name']), {
                                'sets': done_ex['sets'], 'date': s['date'],
                                'source': done_ex.get('source', 'watch'),
                                **({'note': done_ex['note']} if done_ex.get('note') else {})})
                for ex in exercises:
                    ex['last'] = last.get(strength.name_key(ex['name']))
        except sqlite3.Error:
            pass
        finally:
            conn.close()
    return {
        'id': session.id,
        'date': session.date,
        'kind': session.kind,
        'title': session.title,
        'minutes': session.minutes,
        'rationale': session.rationale,
        'exercises': exercises,
        'strength_goal': strength_goal_for(db, user.id) if session.kind == 'strength' else None,
        'status': session.status,
        'activity_id': session.activity_id,
        'done_exercises': done_exercises,
        'sent_to_watch': bool(session.garmin_workout_id),
        'checked': sorted(set(session.checked or [])),
        'skip_reason': session.skip_reason,
        'analysis': session.analysis,
    }
