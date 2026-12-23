"""Climb and descent of GPS activities from the terrain under the route, into
app.db (activity_elevation).

The watch's elevation is barometric and drifts: Cork runs that never leave
0-25 m of terrain logged +458 m in 6 km, a peak of 464 m, or a low of -219 m,
and a loop's gain and loss rarely match. The coach read that as hilly running
and judged the pace by it. None of the watch's figures (activity.elevation_*,
min/max_elevation, trackpoint altitude_m) are used anywhere.

Instead the route is sampled every SAMPLE_M metres along the track and each
point looked up on Open-Meteo's elevation API (Copernicus GLO-90, a 90 m
terrain model; free, no key, the same provider as the weather). A rise or fall
counts once it passes STEP_M from the last counted point, so the grid's noise
on the flat adds nothing. A 90 m grid smooths short, steep banks, so a hill
reps session reads a little flatter than it ran.

Filled after each sync; backfill_elevation.py does the history. Activities
with no GPS track (treadmill, erg) never get a row, and with no row nothing
shows elevation: Garmin's figure is never a fallback.

garmin.db is only read here.
"""
import math
import sqlite3
import time
from datetime import datetime

import requests

import database
from models import ActivityElevation

ELEVATION_URL = 'https://api.open-meteo.com/v1/elevation'
SOURCE = 'copernicus90'
SAMPLE_M = 50  # metres along the track between looked-up points
STEP_M = 3  # a rise or fall counts once it passes this
BATCH = 100  # points per request, Open-Meteo's maximum


def _metres(a, b):
    """Great-circle distance between two (lat, lon) points"""
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(h))


def sample_route(points, every=SAMPLE_M):
    """The first point, then one each `every` metres along the track, and the
    last point. `points` are (lat, lon) in track order"""
    if not points:
        return []
    out, since = [points[0]], 0.0
    for prev, p in zip(points, points[1:]):
        since += _metres(prev, p)
        if since >= every:
            out.append(p)
            since = 0.0
    if len(points) > 1 and out[-1] is not points[-1]:
        out.append(points[-1])
    return out


def climb(heights, step=STEP_M):
    """(gain, loss) in metres: a change counts once it passes `step` from the
    last counted height"""
    gain = loss = 0.0
    if not heights:
        return gain, loss
    ref = heights[0]
    for h in heights[1:]:
        if h - ref >= step:
            gain += h - ref
            ref = h
        elif ref - h >= step:
            loss += ref - h
            ref = h
    return gain, loss


def fetch_heights(points, get=requests.get):
    """Terrain height (m) of each (lat, lon), in BATCH-sized requests. Raises
    requests.RequestException on a network error or a refusal (429 included)"""
    heights = []
    for i in range(0, len(points), BATCH):
        chunk = points[i:i + BATCH]
        resp = get(ELEVATION_URL, params={
            'latitude': ','.join(f'{p[0]:.5f}' for p in chunk),
            'longitude': ','.join(f'{p[1]:.5f}' for p in chunk),
        }, timeout=30)
        resp.raise_for_status()
        got = resp.json().get('elevation') or []
        if len(got) != len(chunk):
            raise requests.RequestException(f'expected {len(chunk)} heights, got {len(got)}')
        heights.extend(got)
    return heights


def route_elevation(points, get=requests.get):
    """{gain_m, loss_m, min_m, max_m, samples} for a track of (lat, lon), or
    None when there's too little of it to measure"""
    sampled = sample_route(points)
    if len(sampled) < 2:
        return None
    heights = [h for h in fetch_heights(sampled, get=get) if h is not None]
    if len(heights) < 2:
        return None
    gain, loss = climb(heights)
    return {'gain_m': round(gain), 'loss_m': round(loss), 'min_m': round(min(heights)),
            'max_m': round(max(heights)), 'samples': len(sampled)}


def _gps_activity_ids(conn):
    return [r[0] for r in conn.execute("""
        SELECT activity_id FROM activity
        WHERE start_latitude IS NOT NULL AND start_longitude IS NOT NULL
        ORDER BY start_time_local DESC
    """)]


def _track(conn, activity_id):
    return conn.execute("""
        SELECT latitude, longitude FROM activity_trackpoints
        WHERE activity_id = ? AND latitude IS NOT NULL AND longitude IS NOT NULL
        ORDER BY seq
    """, (activity_id,)).fetchall()


def limit_wait(exc):
    """Seconds to wait out an Open-Meteo rate limit (429), or None for any
    other error. Each point counts as one call against 600 a minute, 5,000
    an hour and 10,000 a day; the body says which one was hit"""
    resp = getattr(exc, 'response', None)
    if resp is None or getattr(resp, 'status_code', None) != 429:
        return None
    try:
        reason = (resp.json() or {}).get('reason', '')
    except ValueError:
        reason = ''
    return 60 if 'Minutely' in reason else 3600


def enrich_activities(user_id, garmin_db_path, pause=0.0, get=requests.get,
                      per_point=0.0, wait_on_limit=False, sleep=time.sleep) -> int:
    """Terrain elevation for each GPS activity with none in app.db yet,
    newest first. Returns how many rows were written. Stops at the first
    network error or refusal, leaving the rest for the next run, unless
    `wait_on_limit` (the backfill): then a rate limit is waited out and the
    same activity retried. `per_point` seconds are slept for each point
    looked up, to stay under the hourly cap. An activity whose track isn't in
    garmin.db yet is left for a later run"""
    if not garmin_db_path.exists():
        return 0
    db = database.SessionLocal()
    conn = sqlite3.connect(f'file:{garmin_db_path}?mode=ro', uri=True, timeout=30)
    written = 0
    try:
        have = {r[0] for r in db.query(ActivityElevation.activity_id).filter_by(user_id=user_id)}
        for activity_id in _gps_activity_ids(conn):
            if activity_id in have:
                continue
            track = _track(conn, activity_id)
            if len(track) < 2:
                continue
            elevation = None
            while True:
                try:
                    elevation = route_elevation(track, get=get)
                    break
                except requests.RequestException as e:
                    wait = limit_wait(e) if wait_on_limit else None
                    if wait is None:
                        print(f"Elevation: Open-Meteo request failed, stopping for now: {e}")
                        return written
                    print(f"Elevation: Open-Meteo rate limit, waiting {wait} s ({written} done)",
                          flush=True)
                    sleep(wait)
            wait = pause + per_point * (elevation['samples'] if elevation else 0)
            if wait:
                sleep(wait)
            if not elevation:
                continue
            db.add(ActivityElevation(user_id=user_id, activity_id=activity_id, source=SOURCE,
                                     fetched_at=datetime.utcnow(), **elevation))
            db.commit()
            written += 1
        return written
    finally:
        conn.close()
        db.close()


def elevation_for(user_id, activity_ids=None) -> dict:
    """{activity_id: {gain_m, loss_m, min_m, max_m}} from app.db, for the
    given ids (all of the athlete's when None). Activities with no figure are
    simply absent"""
    db = database.SessionLocal()
    try:
        q = db.query(ActivityElevation).filter_by(user_id=user_id)
        if activity_ids is not None:
            ids = [int(i) for i in activity_ids if i is not None]
            if not ids:
                return {}
            q = q.filter(ActivityElevation.activity_id.in_(ids))
        return {e.activity_id: {'gain_m': e.gain_m, 'loss_m': e.loss_m,
                                'min_m': e.min_m, 'max_m': e.max_m} for e in q}
    finally:
        db.close()


def gain_for(user_id, activity_id):
    """One activity's terrain climb in metres, or None"""
    e = elevation_for(user_id, [activity_id]).get(int(activity_id))
    return e['gain_m'] if e else None
