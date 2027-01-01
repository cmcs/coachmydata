"""
Strength history from Garmin — what was actually lifted, set by set

Garmin records each strength session's sets in activity_exercise_sets:
exercise category + name, reps, weight (in GRAMS) and duration. Rest periods
are rows with no category; sets Garmin couldn't identify are UNKNOWN with no
name. Exercise names are mapped to the Garmin Connect catalog's display names
(garminconnect.exercises), the same names a strength workout sent to the watch
uses, so a suggestion and what gets logged speak one vocabulary.
"""
import re
from datetime import date, timedelta

from garminconnect import exercises as catalog

STRENGTH_SQL = "a.activity_type = 'strength_training'"

_BY_KEY = {(e['category'], e['exercise']): e['name'] for e in catalog.EXERCISES}


def display_name(category, name):
    """Garmin's display name for a category/exercise pair, e.g.
    ('BENCH_PRESS', 'DUMBBELL_FLOOR_PRESS') -> 'Dumbbell Floor Press'"""
    if (category, name or '') in _BY_KEY:
        return _BY_KEY[(category, name or '')]
    words = (name or category or '').replace('_', ' ').lower()
    return words[:1].upper() + words[1:]


def name_key(name):
    """An exercise name for matching: 'Push up', 'push-up' and 'Push-up' are one
    exercise (the coach's prescriptions and Garmin's catalog spell them differently)"""
    return re.sub(r'[^a-z0-9]', '', (name or '').lower())


def resolve(display):
    """Catalog entry {name, category, exercise} for a display name, matched
    exactly, then case-insensitively; None if Garmin has no such exercise"""
    if not display:
        return None
    entry = catalog.resolve(display)
    if entry:
        return entry
    wanted = display.strip().lower()
    for e in catalog.EXERCISES:
        if e['name'].lower() == wanted:
            return e
    wanted = name_key(display)
    for e in catalog.EXERCISES:
        if name_key(e['name']) == wanted:
            return e
    return None


def _is_real_set(category, name):
    if not category:
        return False                       # a rest period
    if category == 'UNKNOWN' and not name:
        return False                       # Garmin couldn't tell what it was
    return True


def sessions(conn, days=90, today=None, user_id=None, db=None):
    """Strength sessions in the last `days` days, newest first: date, minutes
    and the exercises done, each with its working sets (reps, kg, seconds) and
    its source. Watch-logged only without `user_id`; with it, also exercises
    ticked off on optional session cards and sets logged in chat
    (strength_log.py). On a day with both, a ticked exercise replaces the
    watch's sets for that exercise; the rest of the watch session stays"""
    today = today or date.today()
    watch = _watch_sessions(conn, days, today)
    if not user_id:
        return watch
    import strength_log
    app = strength_log.app_sessions(user_id, today - timedelta(days=days - 1), today, db=db)
    ticked_by_day = {}
    for s in app:
        if s['source'] == 'ticked':
            ticked_by_day.setdefault(s['date'], set()).update(name_key(e['name']) for e in s['exercises'])
    for s in watch:
        ticked = ticked_by_day.get(s['date'])
        if ticked:
            s['exercises'] = [e for e in s['exercises'] if name_key(e['name']) not in ticked]
    merged = [s for s in watch if s['exercises']] + app
    # Newest first; a sort is stable, so same-day sessions keep watch, ticked, chat order
    return sorted(merged, key=lambda s: s['date'], reverse=True)


def _watch_sessions(conn, days, today):
    since = str(today - timedelta(days=days - 1))
    rows = conn.execute(f"""
        SELECT a.activity_id, DATE(a.start_time_local), a.duration_seconds,
               s.set_number, s.exercise_category, s.exercise_name, s.reps, s.weight, s.duration_seconds
        FROM activity a JOIN activity_exercise_sets s ON s.activity_id = a.activity_id
        WHERE {STRENGTH_SQL} AND DATE(a.start_time_local) >= ?
        ORDER BY a.start_time_local DESC, s.set_number
    """, (since,)).fetchall()

    by_activity = {}
    for aid, day, dur, _n, category, name, reps, weight_g, secs in rows:
        session = by_activity.setdefault(aid, {
            'activity_id': aid, 'date': day, 'source': 'watch',
            'minutes': round((dur or 0) / 60), 'exercises': [],
        })
        if not _is_real_set(category, name):
            continue
        label = display_name(category, name)
        exercises = session['exercises']
        if not exercises or exercises[-1]['name'] != label:
            exercises.append({'name': label, 'category': category, 'exercise': name or '',
                              'source': 'watch', 'sets': []})
        exercises[-1]['sets'].append({
            'reps': reps or None,
            'kg': round(weight_g / 1000, 1) if weight_g else None,
            'seconds': round(secs) if secs and not reps else None,
        })
    return list(by_activity.values())


def activity_session(conn, activity_id, user_id=None, days=90):
    """One strength activity for its coaching report: its own sets as the watch
    logged them, sets ticked off or told to the coach the same day, and the
    sessions of the `days` before it, newest first. None when it isn't a
    strength activity"""
    row = conn.execute(f"""SELECT DATE(a.start_time_local) FROM activity a
                           WHERE a.activity_id = ? AND {STRENGTH_SQL}""", (activity_id,)).fetchone()
    if not row:
        return None
    day = date.fromisoformat(row[0])
    this = next((s for s in _watch_sessions(conn, 1, day) if str(s['activity_id']) == str(activity_id)), None)
    # Later sessions are left out: a report on an old session is about that day
    before = [s for s in sessions(conn, days=days, today=day, user_id=user_id)
              if s['date'] <= row[0] and str(s.get('activity_id')) != str(activity_id)]
    return {
        'exercises': this['exercises'] if this else [],
        'same_day': [s for s in before if s['date'] == row[0]],
        'earlier': [s for s in before if s['date'] < row[0]],
        'days': days,
    }


def _set_key(s):
    """Heavier wins; at the same load, more reps"""
    return (s['kg'] or 0, s['reps'] or 0)


def exercise_progress(conn, days=180, today=None, user_id=None):
    """Per exercise, most recently done first: when it was last done (and how
    it was recorded), how often in the last 4 weeks, the last session's sets
    and the best set in the window"""
    today = today or date.today()
    recent_cutoff = str(today - timedelta(days=27))
    progress = {}
    for session in sessions(conn, days=days, today=today, user_id=user_id):   # newest first
        for ex in session['exercises']:
            p = progress.get(name_key(ex['name']))
            if p is None:
                p = progress[name_key(ex['name'])] = {
                    'name': ex['name'],
                    'last_date': session['date'],
                    'last_source': ex.get('source', 'watch'),
                    'last_sets': ex['sets'],
                    # What was actually done when the name alone doesn't say
                    # (a "Pull up" prescribed as a dead hang)
                    **({'last_note': ex['note']} if ex.get('note') else {}),
                    'best_set': None,
                    'sessions': 0,
                    'sessions_last_4_weeks': 0,
                }
            p['sessions'] += 1
            if session['date'] >= recent_cutoff:
                p['sessions_last_4_weeks'] += 1
            best = max(ex['sets'], key=_set_key)
            if p['best_set'] is None or _set_key(best) > _set_key(p['best_set']):
                p['best_set'] = dict(best, date=session['date'],
                                     **({'note': ex['note']} if ex.get('note') else {}))
    return list(progress.values())


def known_exercises(conn, limit=60):
    """The catalog names of exercises this athlete has logged, most frequent first"""
    rows = conn.execute(f"""
        SELECT s.exercise_category, s.exercise_name, COUNT(*) AS n
        FROM activity a JOIN activity_exercise_sets s ON s.activity_id = a.activity_id
        WHERE {STRENGTH_SQL} AND s.exercise_category IS NOT NULL AND s.exercise_category <> ''
          AND NOT (s.exercise_category = 'UNKNOWN' AND COALESCE(s.exercise_name, '') = '')
        GROUP BY 1, 2 ORDER BY n DESC LIMIT ?
    """, (limit,)).fetchall()
    return [display_name(c, n) for c, n, _ in rows]


def sessions_between(conn, start, end):
    """How many strength activities were logged between two dates (inclusive)"""
    row = conn.execute(f"""
        SELECT COUNT(*) FROM activity a
        WHERE {STRENGTH_SQL} AND DATE(a.start_time_local) BETWEEN ? AND ?
    """, (str(start), str(end))).fetchone()
    return row[0] if row else 0


def strength_history(conn, days=90, today=None, user_id=None):
    """The coach's view: recent sessions plus per-exercise progression, from
    the watch, ticked-off cards and sets logged in chat (with `user_id`)"""
    today = today or date.today()
    recent = sessions(conn, days=days, today=today, user_id=user_id)
    last = conn.execute(f"SELECT MAX(DATE(a.start_time_local)) FROM activity a WHERE {STRENGTH_SQL}").fetchone()[0]
    return {
        'sessions': recent[:8],
        'exercises': exercise_progress(conn, days=max(days, 180), today=today, user_id=user_id),
        'sessions_in_window': len(recent),
        'last_session_date': last,
        'days_since_last_session': (today - date.fromisoformat(last)).days if last else None,
        'note': ('Sets as reps, kg (blank = bodyweight), seconds for timed holds. Each exercise '
                 'has a source: watch = logged on the watch (it often records bodyweight sets as '
                 'timed blocks with no reps); ticked = an exercise of your optional session the '
                 'athlete ticked off, which they only do when it was done exactly as prescribed, '
                 'so its sets are the prescription, and its note (last_note, best_set.note) says '
                 'what was actually done when the name alone does not, e.g. a "Pull up" prescribed '
                 'as a dead hang is a hang, not pull-up reps; chat = sets they told you '
                 'about (log_id lets delete_strength_log fix a mistake). On a day with both, '
                 'ticked replaces the watch for that exercise. Rests and sets Garmin could not '
                 'identify are left out, so the history can be partial — a missing exercise is not '
                 'a weakness. last_session_date / days_since_last_session count watch sessions '
                 'only; optional_session_history has strength sessions per week. Exercise names '
                 'are Garmin catalog names; use the same names when prescribing.'),
    }
