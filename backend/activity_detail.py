"""
One activity for the activity view: its stats, route, weather and the wind
along the route. No model call — the coaching report is asked for separately.

- route: the GPS track as [[lat, lon], ...] for the map (from garmin.db's
  activity_trackpoints, read only); none for indoor activities
- weather: Open-Meteo's weather from app.db (weather_enrichment.py), with
  `hours` across the activity, each marked with whether it was under way.
  Fetched now if the activity has none yet, or only a row from before hours
  were kept
- garmin_weather: Garmin's own reading (nearest airport station, °F/mph
  converted), shown as a footnote only: never given to the coach
- pace: per route segment, seconds per km over about PACE_WINDOW_M around
  it; None where stopped (slower than STOPPED_SEC_PER_KM). The map colours the
  route by this by default
- hr: per route segment, heart rate (bpm, the mean of its two ends); None
  without a reading
- hr_zones: Garmin's zone floors for the activity's sport (garmin.db
  hr_zones: RUNNING, CYCLING, else DEFAULT), [z1, z2, z3, z4, z5] bpm, for
  colouring the route by HR zone
- wind: per route segment, the wind component along the direction of travel
  in km/h, positive into a headwind, negative with a tailwind
"""
import json
import math
import sqlite3
from datetime import datetime, timedelta

import terrain_elevation
import weather_enrichment

MAX_ROUTE_POINTS = 600  # plenty for a smooth line on the map
MIN_ROUTE_POINTS = 10   # same as route_shape: fewer isn't a route
PACE_WINDOW_M = 100     # short enough for a ~15 s stride to show (200 m averaged strides away; 50 m speckled even runs)
STOPPED_SEC_PER_KM = 1200  # slower than 20:00/km is standing, not moving


def activity_detail(garmin_db_path, activity_id, user_id, fetch_weather=True):
    """Everything the activity view shows, or None for an unknown activity"""
    conn = sqlite3.connect(f'file:{garmin_db_path}?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute('SELECT * FROM activity WHERE activity_id = ?', (int(activity_id),)).fetchone()
        if not row:
            return None
        summary = _summary(row)
        summary['elevation_gain'] = terrain_elevation.gain_for(user_id, activity_id)
        track, track_hr = _track(conn, activity_id)
        hr_zones = _hr_zones(conn, row['activity_type'])
        garmin_weather = _garmin_weather(conn, activity_id)
    finally:
        conn.close()

    start_local = _parse(row['start_time_local'])
    # Local minus UTC: GPS points are in UTC, the weather hours local
    offset = start_local - _parse(row['start_time_gmt']) if row['start_time_gmt'] else timedelta(0)

    weather = None
    try:
        weather = (weather_enrichment.ensure_hours(user_id, garmin_db_path, activity_id)
                   if fetch_weather else weather_enrichment.weather_for(user_id, activity_id))
    except Exception as e:
        print(f"[activity_detail] no weather for {activity_id}: {e}")
    if weather and weather.get('hours'):
        weather = _mark_hours(weather, row['start_time_local'], row['duration_seconds'])

    hours = (weather or {}).get('hours')
    return {
        'activity_id': str(activity_id),
        'summary': summary,
        'route': [[lat, lon] for lat, lon, _ in track] or None,
        'weather': weather,
        'garmin_weather': garmin_weather,
        'pace': _pace_along(track) if track else None,
        'hr': _hr_along(track_hr) if track else None,
        'hr_zones': hr_zones,
        'wind': _wind_along(track, hours, offset) if hours and track else None,
    }


def _parse(text):
    """'YYYY-MM-DD HH:MM:SS' or ISO (with T, Z or no seconds) as a naive datetime"""
    return datetime.fromisoformat(str(text).strip().replace('Z', '').replace('T', ' ')[:19])


def _summary(row):
    distance_km = round(row['distance_meters'] / 1000, 2) if row['distance_meters'] else None
    moving = row['moving_duration_seconds'] or row['duration_seconds']
    return {
        'name': row['activity_name'],
        'type': row['activity_type'],
        'start_time_local': row['start_time_local'],
        'distance_km': distance_km,
        'duration_seconds': row['duration_seconds'],
        'moving_seconds': moving,
        # sec per km on moving time, as Garmin shows it
        'pace_sec_per_km': round(moving / distance_km) if distance_km and moving else None,
        'average_hr': row['average_hr'],
        'max_hr': row['max_hr'],
        # Filled from the terrain under the route by activity_detail(); the
        # watch's barometric elevation_gain drifts by hundreds of metres
        'elevation_gain': None,
        'calories': row['calories'],
        'location_name': row['location_name'],
    }


def _has_table(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def _track(conn, activity_id):
    """[(lat, lon, utc datetime | None)] thinned to MAX_ROUTE_POINTS, and the
    heart rate at each of those points (None where there's no reading)"""
    if not _has_table(conn, 'activity_trackpoints'):
        return [], []
    cols = {r[1] for r in conn.execute('PRAGMA table_info(activity_trackpoints)')}
    hr_col = 'heart_rate_bpm' if 'heart_rate_bpm' in cols else 'NULL'
    rows = conn.execute(
        f'SELECT latitude, longitude, timestamp_utc, {hr_col} FROM activity_trackpoints '
        'WHERE activity_id = ? AND latitude IS NOT NULL AND longitude IS NOT NULL '
        'AND NOT (latitude = 0 AND longitude = 0) ORDER BY seq', (int(activity_id),)
    ).fetchall()
    if len(rows) < MIN_ROUTE_POINTS:
        return [], []
    if len(rows) > MAX_ROUTE_POINTS:
        step = len(rows) / MAX_ROUTE_POINTS
        rows = [rows[int(i * step)] for i in range(MAX_ROUTE_POINTS)] + [rows[-1]]
    track = [(round(lat, 6), round(lon, 6), _parse(ts) if ts else None) for lat, lon, ts, _ in rows]
    return track, [hr for _, _, _, hr in rows]


def _hr_along(hr):
    """Heart rate for each segment: the mean of its two ends, or the one end
    that has a reading; None if the activity has no HR at all"""
    if not any(h for h in hr):
        return None
    out = []
    for a, b in zip(hr, hr[1:]):
        known = [h for h in (a, b) if h]
        out.append(round(sum(known) / len(known)) if known else None)
    return out


def _hr_zones(conn, activity_type):
    """Garmin's HR zone floors [z1..z5] for this sport, else its DEFAULT set;
    None if garmin.db has none"""
    if not _has_table(conn, 'hr_zones'):
        return None
    sport = ('RUNNING' if 'run' in (activity_type or '')
             else 'CYCLING' if any(k in (activity_type or '') for k in ('cycl', 'bik'))
             else 'DEFAULT')
    by_sport = {}
    for (raw,) in conn.execute('SELECT raw_json FROM hr_zones ORDER BY id'):
        try:
            z = json.loads(raw)
        except (TypeError, ValueError):
            continue
        floors = [z.get(f'zone{i}Floor') for i in range(1, 6)]
        if all(isinstance(f, (int, float)) and f > 0 for f in floors):
            by_sport[z.get('sport')] = floors  # later rows win
    return by_sport.get(sport) or by_sport.get('DEFAULT')


def _garmin_weather(conn, activity_id):
    """Garmin's reading in °C and km/h, or None. Its weather API gives °F and
    mph (52 °F on 27 Oct 2026 matched Open-Meteo's 11.4 °C)."""
    if not _has_table(conn, 'activity_weather'):
        return None
    row = conn.execute(
        'SELECT temperature, wind_speed, weather_type, raw_json '
        'FROM activity_weather WHERE activity_id = ?', (int(activity_id),)
    ).fetchone()
    if not row or row['temperature'] is None:
        return None
    station = None
    try:
        station = (json.loads(row['raw_json'] or '{}').get('weatherStationDTO') or {}).get('name')
    except ValueError:
        pass
    return {
        'temp_c': round((row['temperature'] - 32) * 5 / 9, 1),
        'wind_kmh': round(row['wind_speed'] * 1.609344) if row['wind_speed'] is not None else None,
        'conditions': row['weather_type'],
        'station': station,
    }


def _mark_hours(weather, start_local, duration_s):
    """Each hour with its label and whether the activity was under way in it,
    plus `headline`: the index of the warmest hour while out (the first, if
    tied), which the view leads with, and that hour's `conditions`. The
    midpoint hour the stored values are for read 18 for the 2024 Cork
    marathon, which finished at 20 in full sun. With no hour while out, the
    midpoint hour"""
    start = _parse(start_local)
    end = start + timedelta(seconds=duration_s or 0)
    midpoint = weather_enrichment.weather_hour(start_local, duration_s)
    hours, headline = [], None
    for hour in weather['hours']:
        at = _parse(hour['time'])
        if at == midpoint:
            headline = len(hours)
        hours.append(dict(hour, label=at.strftime('%H:%M'),
                          during=at < end and at + timedelta(hours=1) > start))
    out = [i for i, h in enumerate(hours) if h['during'] and h.get('temp_c') is not None]
    if out:
        headline = max(out, key=lambda i: (hours[i]['temp_c'], -i))
        code = hours[headline].get('code')
        weather = dict(weather, conditions=weather_enrichment.WMO_CODES.get(code, weather['conditions']))
    return dict(weather, hours=hours, headline=headline)


def _wind_along(track, hours, offset):
    """Headwind component (km/h) for each segment of the track, using the wind
    of the local hour the segment was run in; None if the track has no times"""
    if any(t is None for _, _, t in track):
        return None
    by_hour = {_parse(h['time']): h for h in hours}
    components = []
    for (lat1, lon1, t1), (lat2, lon2, _) in zip(track, track[1:]):
        hour = by_hour.get((t1 + offset).replace(minute=0, second=0, microsecond=0))
        standing = (lat1, lon1) == (lat2, lon2)  # no direction of travel
        if standing or not hour or hour.get('wind_kmh') is None or hour.get('wind_dir') is None:
            components.append(None)
            continue
        heading = _bearing(lat1, lon1, lat2, lon2)
        # Wind direction is where it blows FROM: running straight towards it
        # (heading == wind_dir) is a full headwind
        components.append(round(hour['wind_kmh'] * math.cos(math.radians(hour['wind_dir'] - heading)), 1))
    return components


def _pace_along(track):
    """Seconds per km for each segment of the track, measured over about
    PACE_WINDOW_M centred on it; None if stopped, or if the track has no times"""
    if any(t is None for _, _, t in track):
        return None
    dist = [0.0]
    for (lat1, lon1, _), (lat2, lon2, _) in zip(track, track[1:]):
        dist.append(dist[-1] + _metres(lat1, lon1, lat2, lon2))
    secs = [t.timestamp() for _, _, t in track]
    last = len(track) - 1
    half = PACE_WINDOW_M / 2
    paces = []
    for i in range(last):
        mid = (dist[i] + dist[i + 1]) / 2
        a, b = i, i + 1
        while a > 0 and mid - dist[a] < half:
            a -= 1
        while b < last and dist[b] - mid < half:
            b += 1
        metres, seconds = dist[b] - dist[a], secs[b] - secs[a]
        if metres <= 0 or seconds <= 0:
            paces.append(None)
            continue
        pace = seconds / (metres / 1000)
        paces.append(round(pace) if pace <= STOPPED_SEC_PER_KM else None)
    return paces


def _metres(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(h))


def _bearing(lat1, lon1, lat2, lon2):
    """Initial compass bearing from point 1 to point 2, degrees"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360
