"""
Rowing metrics — erg (indoor_rowing) and on the water (rowing_v2)

Garmin keeps the rowing numbers off the activity row: stroke rate, max rate,
strokes and stroke distance live on each lap (activity_splits.raw_json), and
every trackpoint carries a cadence. Water rows auto-lap every 500 m and stop
for rests, so their split uses moving time. Erg sessions from a watch that
isn't paired to the erg have no real distance — whatever Garmin reports there
is an estimate: it's reported (flagged) but never turned into a split, and
water splits are only given when they're ones a rower could row.
"""
import json

ERG_TYPES = ('indoor_rowing',)
WATER_TYPES = ('rowing_v2', 'rowing')
ERG_SQL = "activity_type = 'indoor_rowing'"
WATER_SQL = "activity_type IN ('rowing_v2', 'rowing')"
ROW_SQL = f"({ERG_SQL} OR {WATER_SQL})"

# /500m splits outside 1:20-5:00 aren't rowing — a watch's distance guess
# on an unpaired erg, or a session that's mostly sitting still. 5:00 leaves
# room for easy paddling on the water.
PLAUSIBLE_SPLIT_S = (80, 300)
# Water rows start and end with a few-metre lap from pressing the button
STUB_LAP_M = 50


def row_kind(activity_type):
    if activity_type in ERG_TYPES:
        return 'erg'
    if activity_type in WATER_TYPES:
        return 'water'
    return None


def split_seconds(distance_m, seconds):
    """Seconds per 500 m, or None if there's no distance or it's implausible"""
    if not distance_m or not seconds or distance_m <= 0:
        return None
    split = seconds * 500.0 / distance_m
    lo, hi = PLAUSIBLE_SPLIT_S
    return split if lo <= split <= hi else None


def format_split(split_s):
    """125.3 -> '2:05.3'"""
    if split_s is None:
        return None
    minutes, seconds = divmod(split_s, 60)
    return f"{int(minutes)}:{seconds:04.1f}"


def split_500(distance_m, seconds):
    return format_split(split_seconds(distance_m, seconds))


def _lap(row, kind):
    """One activity_splits row -> lap dict, or None for a stub"""
    split_number, distance_m, duration_s, avg_hr, max_hr, total_strokes, raw = row
    data = {}
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            pass
    if kind == 'water' and (distance_m or 0) < STUB_LAP_M:
        return None
    moving_s = data.get('movingDuration') or duration_s
    spm = data.get('averageStrokeCadence') or None
    return {
        'lap': split_number,
        'distance_m': round(distance_m) if distance_m else None,
        'seconds': round(duration_s or 0, 1),
        'split': split_500(distance_m, moving_s) if kind == 'water' else None,
        'spm': spm,
        'max_spm': data.get('maxStrokeCadence') or None,
        'strokes': total_strokes or data.get('totalNumberOfStrokes') or None,
        'stroke_distance_m': round(data['averageStrokeDistance'], 2) if data.get('averageStrokeDistance') else None,
        'avg_hr': round(avg_hr) if avg_hr else None,
        'max_hr': round(max_hr) if max_hr else None,
    }


def laps_by_activity(conn, activities):
    """{activity_id: [lap, ...]} for {activity_id: kind}, in one query"""
    if not activities:
        return {}
    ids = list(activities)
    rows = conn.execute(
        f"SELECT activity_id, split_number, distance_meters, duration_seconds, average_hr, "
        f"max_hr, total_strokes, raw_json FROM activity_splits "
        f"WHERE activity_id IN ({','.join('?' * len(ids))}) ORDER BY activity_id, split_number",
        ids,
    ).fetchall()
    laps = {aid: [] for aid in ids}
    for aid, *rest in rows:
        lap = _lap(rest, activities[aid])
        if lap:
            laps[aid].append(lap)
    return laps


def _trackpoint_spm(conn, ids):
    if not ids:
        return {}
    rows = conn.execute(
        f"SELECT activity_id, AVG(cadence) FROM activity_trackpoints "
        f"WHERE activity_id IN ({','.join('?' * len(ids))}) AND cadence > 0 GROUP BY activity_id",
        list(ids),
    ).fetchall()
    return {aid: round(avg) for aid, avg in rows if avg}


def session_metrics(conn, rows):
    """Rowing summaries for activity rows.

    rows: dicts with activity_id, activity_type, start_time_local, activity_name,
    distance_meters, duration_seconds, moving_duration_seconds, average_hr,
    max_hr, training_load. Non-rowing rows are skipped. Returns
    {activity_id: metrics}.
    """
    kinds = {r['activity_id']: row_kind(r['activity_type']) for r in rows}
    kinds = {aid: k for aid, k in kinds.items() if k}
    laps = laps_by_activity(conn, kinds)

    out, need_fallback = {}, []
    for r in rows:
        aid = r['activity_id']
        kind = kinds.get(aid)
        if not kind:
            continue
        session_laps = laps.get(aid, [])
        timed = [(lap['spm'], lap['seconds']) for lap in session_laps if lap['spm'] and lap['seconds']]
        total_t = sum(t for _, t in timed)
        spm = round(sum(s * t for s, t in timed) / total_t) if total_t else None
        if spm is None:
            need_fallback.append(aid)

        duration = r.get('duration_seconds') or 0
        moving = r.get('moving_duration_seconds') or 0
        timing = moving if kind == 'water' and moving else duration
        distance = r.get('distance_meters') or 0
        # A total from laps that only partly counted strokes would undercount
        strokes = (sum(lap['strokes'] for lap in session_laps)
                   if session_laps and all(lap['strokes'] for lap in session_laps) else None)
        max_spms = [lap['max_spm'] for lap in session_laps if lap['max_spm']]

        out[aid] = {
            'activity_id': aid,
            'date': (r.get('start_time_local') or '')[:16],
            'name': r.get('activity_name'),
            'kind': kind,
            'minutes': round(duration / 60, 1),
            'moving_minutes': round(moving / 60, 1) if kind == 'water' and moving else None,
            # Erg distance from an unpaired watch is a guess; flag rather than hide it
            'km': round(distance / 1000, 2) if distance else None,
            'distance_estimated': kind == 'erg' and bool(distance),
            # No split from a guessed erg distance — it would look measured
            'split': split_500(distance, timing) if kind == 'water' else None,
            'spm': spm,
            'max_spm': max(max_spms) if max_spms else None,
            'strokes': strokes,
            'avg_hr': round(r['average_hr']) if r.get('average_hr') else None,
            'max_hr': round(r['max_hr']) if r.get('max_hr') else None,
            'training_load': round(r['training_load']) if r.get('training_load') else None,
        }

    for aid, spm in _trackpoint_spm(conn, need_fallback).items():
        out[aid]['spm'] = spm
    return out


SESSION_COLUMNS = ('activity_id, activity_type, start_time_local, activity_name, distance_meters, '
                   'duration_seconds, moving_duration_seconds, average_hr, max_hr, training_load')


def fetch_sessions(conn, where='1=1', params=(), limit=None):
    """Rowing session metrics matching an extra WHERE clause, newest first"""
    sql = (f"SELECT {SESSION_COLUMNS} FROM activity WHERE {ROW_SQL} AND ({where}) "
           f"ORDER BY start_time_local DESC")
    if limit:
        sql += f" LIMIT {int(limit)}"
    cursor = conn.execute(sql, params)
    cols = [c[0] for c in cursor.description]
    rows = [dict(zip(cols, r)) for r in cursor.fetchall()]
    metrics = session_metrics(conn, rows)
    return [metrics[r['activity_id']] for r in rows if r['activity_id'] in metrics]
