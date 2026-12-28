"""Shoes by run type, and the shoe on each run.

The athlete picks a Speed, a Long run and a General shoe in Settings
(AthleteProfile.shoes_json). After a sync has matched runs to the plan,
sync_shoes puts the right pair on each newly matched run in Garmin Connect,
which keeps the mileage. Each run is set once (ActivityShoes.handled), so a
later correction sticks. Runs outside the plan are left as Garmin has them.

garmin-givemydata syncs the list of gear but not which gear a run used, so
that is read from Garmin here: the last FILL_DAYS once, when shoes are first
saved, then one call per new run. No new run means no Garmin session.

Garmin writes gear ids with dashes in the synced list and without them on an
activity; gear_key makes them the same.
"""
import logging
import sqlite3
import uuid
from datetime import datetime, timedelta

from errors import UserError
from garmin_router import RUN_SQL
from models import ActivityShoes, AthleteProfile, TrainingPlan, TrainingWorkout
from paths import garmin_db_for

log = logging.getLogger(__name__)

SLOTS = ('speed', 'long', 'general')
SLOT_FOR_TYPE = {'intervals': 'speed', 'tempo': 'speed', 'long': 'long', 'easy': 'general'}
FILL_DAYS = 60


class SyncRunning(Exception):
    """A sync is using the Garmin session"""


def gear_key(gear_id):
    return str(uuid.UUID(str(gear_id)))


def _connect(email):
    return sqlite3.connect(f'file:{garmin_db_for(email)}?mode=ro', uri=True, timeout=30)


def available(email):
    """The athlete's active shoes, from the synced gear list"""
    if not garmin_db_for(email).exists():
        return []
    conn = _connect(email)
    try:
        rows = conn.execute("""
            SELECT gear_id, display_name, brand, distance_used_meters, max_usage_distance_meters
            FROM gear WHERE UPPER(gear_type) = 'SHOES' AND UPPER(status) = 'ACTIVE'
            ORDER BY COALESCE(display_name, brand)""").fetchall()
    except sqlite3.OperationalError:  # a garmin.db from before gear was synced
        return []
    finally:
        conn.close()
    return [{'id': gear_key(g), 'name': name or brand or 'Shoes', 'brand': brand,
             'km': round((used or 0) / 1000), 'max_km': round(limit / 1000) if limit else None}
            for g, name, brand, used, limit in rows]


def clean_choices(email, data, previous):
    """Settings' {speed, long, general} as stored on the profile. ValueError if
    one isn't an active shoe of this athlete's"""
    if not isinstance(data, dict):
        raise ValueError('shoes_json must be an object')
    ids = {s['id'] for s in available(email)}
    previous = previous or {}
    out = {'since': previous.get('since') or datetime.utcnow().isoformat(timespec='seconds'),
           'filled': previous.get('filled', False)}
    for slot in SLOTS:
        choice = data.get(slot) or None
        # A pair retired since it was chosen may stay chosen; it's never put on a run
        if choice and choice not in ids and choice != previous.get(slot):
            raise ValueError(f'{slot}: not one of your active Garmin shoes')
        out[slot] = choice
    return out


def add_shoes(db, user_id, activities):
    """Attach `shoe` to each activity dict that has an `id`: {id, name} as Garmin
    has it (both None for no shoe), or None where it isn't tracked"""
    ids = [int(a['id']) for a in activities]
    rows = {r.activity_id: r for r in db.query(ActivityShoes).filter(
        ActivityShoes.user_id == user_id, ActivityShoes.activity_id.in_(ids))}
    for a in activities:
        a['shoe'] = _shoe_json(rows.get(int(a['id'])))


def _shoe_json(row):
    if not row:
        return None
    shoes = row.shoes or []
    return {'id': shoes[0]['id'] if shoes else None,
            'name': ' + '.join(s['name'] for s in shoes) or None}


# --- Garmin ------------------------------------------------------------------

def _garmin(settings, email):
    from garmin_connect_api import garmin_session
    return garmin_session(settings, email)


def read_shoes(client, activity_id):
    """The shoes on an activity in Garmin, [{id, name}]; other gear is ignored"""
    gear = client.api_fetch(f'/gc-api/gear-service/gear/filterGear?activityId={activity_id}')
    if gear is None:
        raise UserError(f'Garmin did not return the gear for activity {activity_id}')
    return [{'id': gear_key(g['uuid']), 'name': g.get('displayName') or g.get('customMakeModel') or 'Shoes'}
            for g in gear if (g.get('gearTypeName') or '').lower() == 'shoes']


def replace_shoe(client, activity_id, gear_id):
    """Leave gear_id (None for no shoe) as the only shoe on the activity.
    Returns the shoes Garmin has on it afterwards"""
    current = read_shoes(client, activity_id)
    if [s['id'] for s in current] == ([gear_id] if gear_id else []):
        return current
    for shoe in current:
        if shoe['id'] != gear_id:
            client.gear_link(shoe['id'], activity_id, link=False)
    if gear_id and gear_id not in {s['id'] for s in current}:
        client.gear_link(gear_id, activity_id)
    after = read_shoes(client, activity_id)
    if [s['id'] for s in after] != ([gear_id] if gear_id else []):
        raise UserError(f'Garmin did not keep the shoe change on activity {activity_id}')
    return after


def _save(db, user_id, activity_id, shoes, handled=None):
    row = db.query(ActivityShoes).filter_by(user_id=user_id, activity_id=int(activity_id)).first()
    if not row:
        row = ActivityShoes(user_id=user_id, activity_id=int(activity_id), handled=False)
        db.add(row)
    row.shoes = shoes
    if handled is not None:
        row.handled = handled
    db.commit()
    return row


def correct(db, user, settings, activity_id, gear_id):
    """The athlete's own correction, straight to Garmin. Refused during a sync"""
    from sync_start import running_sync
    row = db.query(ActivityShoes).filter_by(user_id=user.id, activity_id=int(activity_id)).first()
    if not row:
        raise LookupError("This run's shoe isn't tracked here")
    if gear_id and gear_id not in {s['id'] for s in available(user.email)}:
        raise ValueError('Not one of your active Garmin shoes')
    if running_sync(db, user.id):
        raise SyncRunning('Sync running, try again in a minute')
    with _garmin(settings, user.email) as client:
        shoes = replace_shoe(client, activity_id, gear_id)
    return _shoe_json(_save(db, user.id, activity_id, shoes, handled=True))


# --- after a sync ------------------------------------------------------------

def _runs_since(email, start):
    """{activity_id: start (UTC)} of runs from `start` on"""
    conn = _connect(email)
    try:
        rows = conn.execute(f"""SELECT activity_id, start_time_gmt FROM activity
                                WHERE {RUN_SQL} AND start_time_gmt >= ?""",
                            (start.strftime('%Y-%m-%d %H:%M:%S'),)).fetchall()
    finally:
        conn.close()
    return {int(a): datetime.fromisoformat(str(t).replace('T', ' ')[:19]) for a, t in rows}


def _fill(db, user, client, runs):
    """The shoes on past runs: one call per shoe, not one per run"""
    found = {a: [] for a in runs}
    for shoe in available(user.email):
        worn = client.api_fetch(
            f"/gc-api/activitylist-service/activities/{shoe['id']}/gear?start=0&limit=1000")
        if worn is None:
            raise RuntimeError(f"Garmin did not return the runs for {shoe['name']}")
        for activity in worn:
            if int(activity['activityId']) in found:
                found[int(activity['activityId'])].append({'id': shoe['id'], 'name': shoe['name']})
    for activity_id, shoes in found.items():
        _save(db, user.id, activity_id, shoes)


def _planned(db, user_id):
    """{activity_id: workout type} for completed sessions of the active plan"""
    rows = db.query(TrainingWorkout.actual_activity_id, TrainingWorkout.workout_type).join(
        TrainingPlan, TrainingPlan.id == TrainingWorkout.plan_id).filter(
        TrainingPlan.user_id == user_id, TrainingPlan.status == 'active',
        TrainingWorkout.completed == True, TrainingWorkout.actual_activity_id != None).all()
    return {int(a): kind for a, kind in rows if str(a).isdigit()}


def sync_shoes(db, user, settings):
    """Read the shoe on new runs, and put the chosen pair on newly matched ones.
    Does nothing until shoes are saved in Settings, and opens no Garmin session
    when there's nothing to do. Anything that fails is tried again next sync"""
    profile = db.query(AthleteProfile).filter_by(user_id=user.id).first()
    choices = profile.shoes_json if profile else None
    if not choices or not garmin_db_for(user.email).exists():
        return
    since = datetime.fromisoformat(choices['since'])
    runs = _runs_since(user.email, since - timedelta(days=FILL_DAYS))
    rows = {r.activity_id: r for r in db.query(ActivityShoes).filter_by(user_id=user.id)}

    planned = _planned(db, user.id)
    active = {s['id'] for s in available(user.email)}
    to_set = {}
    for activity_id, started in runs.items():
        kind = planned.get(activity_id)
        row = rows.get(activity_id)
        if kind in SLOT_FOR_TYPE and started >= since and not (row and row.handled):
            choice = choices.get(SLOT_FOR_TYPE[kind])
            to_set[activity_id] = choice if choice in active else None  # None: leave as it is

    fill = not choices.get('filled')
    unread = [] if fill else [a for a in runs if a not in rows]
    if fill or unread or any(to_set.values()):
        with _garmin(settings, user.email) as client:
            if fill:
                _fill(db, user, client, runs)
                db.refresh(profile)  # the choices may have been saved again meanwhile
                profile.shoes_json = {**profile.shoes_json, 'filled': True}
                db.commit()
            for activity_id in {*unread, *(a for a, gear in to_set.items() if gear)}:
                try:
                    db.expire_all()
                    row = db.query(ActivityShoes).filter_by(user_id=user.id, activity_id=activity_id).first()
                    if row and row.handled:
                        continue  # corrected while this waited for the Garmin session
                    if to_set.get(activity_id):
                        _save(db, user.id, activity_id,
                              replace_shoe(client, activity_id, to_set[activity_id]), handled=True)
                    else:
                        _save(db, user.id, activity_id, read_shoes(client, activity_id))
                except Exception:
                    db.rollback()
                    log.exception('Shoe for activity %s not done; next sync retries', activity_id)

    # A run type with no shoe chosen: settled too, so a later choice doesn't reach back
    for activity_id, gear in to_set.items():
        if gear is None:
            db.query(ActivityShoes).filter_by(user_id=user.id, activity_id=activity_id).update({'handled': True})
    db.commit()


def first_fill(user_id):
    """Background: the first read, straight after shoes are first saved. If a
    sync is running, that sync or the next one does it"""
    import database
    from models import User, UserSettings
    from sync_start import running_sync
    db = database.SessionLocal()
    try:
        user = db.get(User, user_id)
        settings = db.query(UserSettings).filter_by(user_id=user_id).first()
        if settings and settings.garmin_password_encrypted and not running_sync(db, user_id):
            sync_shoes(db, user, settings)
    except Exception:
        log.exception('First read of shoes failed; the next sync retries')
    finally:
        db.close()
