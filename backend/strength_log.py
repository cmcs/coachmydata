"""Strength sets done without the watch: exercises ticked off on the optional
session card, and sets told to the coach in chat.

The watch adds little for bodyweight work (it logs most sets as timed blocks
with 0 reps), and the athlete ticks an exercise only when they did it as
prescribed. So a tick counts as done sets at the prescription (sets x reps or
seconds, at load_kg), and what they tell the coach ("just did 2 x 20
push-ups") is logged by log_strength into app.db's strength_log. Both go into
strength.sessions alongside the watch's, each exercise marked with its source:
'watch', 'ticked' or 'chat'. On a day with both, a ticked exercise replaces
the watch's sets for that exercise (strength.sessions does the merge).

Neither counts as a strength session for the 2-3 a week aim: that stays watch
sessions plus fully ticked cards (optional_session.strength_done_between).
"""
from datetime import date, timedelta

import database
from models import OptionalSession, StrengthLog


def _int(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def prescribed_sets(ex):
    """[{reps, kg, seconds}] for a prescribed exercise, done as prescribed"""
    reps = _int(ex.get('reps'))
    seconds = None if reps else _int(ex.get('seconds'))
    kg = ex.get('load_kg') or None
    return [{'reps': reps, 'kg': kg, 'seconds': seconds}
            for _ in range(_int(ex.get('sets')) or 1)]


def ticked_sessions(db, user_id, since, until):
    """One session per optional strength session with ticked exercises between
    two dates (inclusive), newest first. Unticked exercises are left out: a
    tick means done as prescribed, no tick means not"""
    rows = db.query(OptionalSession).filter(
        OptionalSession.user_id == user_id, OptionalSession.kind == 'strength',
        OptionalSession.date >= str(since), OptionalSession.date <= str(until),
    ).order_by(OptionalSession.date.desc()).all()
    out = []
    for s in rows:
        exercises = s.exercises or []
        ticked = sorted({i for i in (s.checked or []) if isinstance(i, int) and 0 <= i < len(exercises)})
        if not ticked:
            continue
        out.append({
            'optional_session_id': s.id, 'date': s.date, 'minutes': s.minutes, 'source': 'ticked',
            'exercises': [{'name': exercises[i]['name'], 'source': 'ticked',
                           'sets': prescribed_sets(exercises[i]),
                           **({'note': exercises[i]['note']} if exercises[i].get('note') else {})}
                          for i in ticked],
        })
    return out


def chat_sessions(db, user_id, since, until):
    """Sets logged in chat between two dates (inclusive), one session per day,
    newest first; each exercise keeps its log id so it can be deleted"""
    rows = db.query(StrengthLog).filter(
        StrengthLog.user_id == user_id,
        StrengthLog.date >= str(since), StrengthLog.date <= str(until),
    ).order_by(StrengthLog.date.desc(), StrengthLog.id).all()
    by_day = {}
    for r in rows:
        day = by_day.setdefault(r.date, {'date': r.date, 'minutes': None, 'source': 'chat',
                                         'exercises': []})
        day['exercises'].append({'name': r.exercise, 'source': 'chat', 'log_id': r.id,
                                 'sets': r.sets, **({'note': r.note} if r.note else {})})
    return list(by_day.values())


def app_sessions(user_id, since, until, db=None):
    """Ticked and chat-logged sessions between two dates, newest first, read
    with the caller's db session if given"""
    own = db is None
    db = db or database.SessionLocal()
    try:
        return (ticked_sessions(db, user_id, since, until)
                + chat_sessions(db, user_id, since, until))
    finally:
        if own:
            db.close()


def _clean_set(s):
    reps, seconds = _int(s.get('reps')), _int(s.get('seconds'))
    if not reps and not seconds:
        return None
    try:
        kg = float(s['kg']) if s.get('kg') not in (None, '', 0) else None
    except (TypeError, ValueError):
        kg = None
    return {'reps': reps, 'kg': kg, 'seconds': None if reps else seconds}


def log(user_id, tool_input, today=None):
    """log_strength: store each exercise's sets for a day (default today)"""
    import strength
    today = today or date.today()
    try:
        day = date.fromisoformat(tool_input.get('date') or str(today))
    except ValueError:
        return {'success': False, 'error': 'date must be YYYY-MM-DD'}
    if day > today:
        return {'success': False, 'error': "Can't log sets for a day that hasn't happened"}
    if day < today - timedelta(days=60):
        return {'success': False, 'error': 'Only the last 60 days can be logged'}
    entries = []
    for ex in tool_input.get('exercises') or []:
        name = (ex.get('name') or '').strip()
        sets = [c for c in (_clean_set(s) for s in ex.get('sets') or []) if c]
        if not name or not sets:
            return {'success': False,
                    'error': f'Each exercise needs a name and at least one set with reps or seconds: {ex}'}
        entry = strength.resolve(name)
        entries.append((entry['name'] if entry else name, sets, (ex.get('note') or '').strip() or None))
    if not entries:
        return {'success': False, 'error': 'Nothing to log'}
    db = database.SessionLocal()
    try:
        rows = [StrengthLog(user_id=user_id, date=str(day), exercise=n, sets=s, note=note)
                for n, s, note in entries]
        db.add_all(rows)
        db.commit()
        return {'success': True, 'date': str(day),
                'logged': [{'id': r.id, 'exercise': r.exercise, 'sets': r.sets,
                            **({'note': r.note} if r.note else {})} for r in rows]}
    finally:
        db.close()


def delete(user_id, tool_input):
    """delete_strength_log: remove the athlete's own logged entries by id"""
    ids = [i for i in (_int(i) for i in tool_input.get('ids') or []) if i]
    if not ids:
        return {'success': False, 'error': 'Give the ids of the entries to remove'}
    db = database.SessionLocal()
    try:
        rows = db.query(StrengthLog).filter(StrengthLog.user_id == user_id,
                                            StrengthLog.id.in_(ids)).all()
        if not rows:
            return {'success': False, 'error': f'No logged sets with ids {ids}'}
        removed = [{'id': r.id, 'date': r.date, 'exercise': r.exercise, 'sets': r.sets} for r in rows]
        for r in rows:
            db.delete(r)
        db.commit()
        return {'success': True, 'removed': removed}
    finally:
        db.close()
