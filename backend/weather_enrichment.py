"""Weather for GPS activities, from Open-Meteo into app.db (activity_weather).

The watch's temperature (activity.min/max_temperature) is read at the wrist,
and Garmin's own activity_weather in garmin.db is the nearest airport station
in °F, so neither is used. Open-Meteo is free with no key (non-commercial,
under 10,000 calls a day, data CC BY 4.0) and gives hourly values at the
activity's own coordinates.

One value per activity: the local hour nearest the run's midpoint. Runs more
than ARCHIVE_LAG_DAYS old use Open-Meteo's historical forecast API (the
high-resolution weather models' archived forecasts, at 1-2 km in Ireland and
the UK); newer ones use the forecast API and are refetched from that archive
once they're that old. Until 22 Nov 2026 old runs came from the ERA5-based
archive API, whose ~9-25 km grid read a degree or two cool in a sunny city
(Cork City Marathon 2024: 18 vs 20 C at the finish); rows still marked
'archive' are refetched.

The same request also gives `hours`: every hour from the one before the
activity started to the one after it ended, for the activity view's hourly
strip and the wind along the route. Rows stored before hours existed get them
the first time the activity is opened (ensure_hours), not by sync.

garmin.db is only read here.
"""
import sqlite3
import time
from datetime import date, datetime, timedelta

import requests

import database
from models import ActivityWeather

ARCHIVE_URL = 'https://historical-forecast-api.open-meteo.com/v1/forecast'
FORECAST_URL = 'https://api.open-meteo.com/v1/forecast'
ARCHIVE_LAG_DAYS = 5  # when a forecast row is refetched from the archive
ERA5_SOURCE = 'archive'  # rows fetched from the ERA5 archive before 22 Nov 2026

HOURLY = ['temperature_2m', 'apparent_temperature', 'relative_humidity_2m', 'wind_speed_10m',
          'wind_direction_10m', 'wind_gusts_10m', 'precipitation', 'weather_code']

# Open-Meteo variable -> its key in each of `hours`
HOUR_KEYS = {
    'temperature_2m': 'temp_c',
    'apparent_temperature': 'feels_c',
    'relative_humidity_2m': 'humidity',
    'wind_speed_10m': 'wind_kmh',
    'wind_direction_10m': 'wind_dir',  # degrees the wind blows FROM
    'wind_gusts_10m': 'gust_kmh',
    'precipitation': 'precip_mm',  # in the hour up to `time`
    'weather_code': 'code',
}

# WMO weather interpretation codes, as Open-Meteo documents them
WMO_CODES = {
    0: 'Clear sky', 1: 'Mainly clear', 2: 'Partly cloudy', 3: 'Overcast',
    45: 'Fog', 48: 'Depositing rime fog',
    51: 'Light drizzle', 53: 'Moderate drizzle', 55: 'Dense drizzle',
    56: 'Light freezing drizzle', 57: 'Dense freezing drizzle',
    61: 'Slight rain', 63: 'Moderate rain', 65: 'Heavy rain',
    66: 'Light freezing rain', 67: 'Heavy freezing rain',
    71: 'Slight snowfall', 73: 'Moderate snowfall', 75: 'Heavy snowfall', 77: 'Snow grains',
    80: 'Slight rain showers', 81: 'Moderate rain showers', 82: 'Violent rain showers',
    85: 'Slight snow showers', 86: 'Heavy snow showers',
    95: 'Thunderstorm', 96: 'Thunderstorm with slight hail', 97: 'Heavy thunderstorm',
    99: 'Thunderstorm with heavy hail',
}


def weather_hour(start_local: str, duration_s) -> datetime:
    """The local hour nearest the activity's midpoint"""
    start = datetime.fromisoformat(str(start_local)[:19])
    mid = start + timedelta(seconds=(duration_s or 0) / 2)
    return (mid + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)


def _source_for(hour: datetime, today: date) -> str:
    return 'historical' if (today - hour.date()).days > ARCHIVE_LAG_DAYS else 'forecast'


def hours_window(start_local: str, duration_s):
    """(first, last) local hours of the activity view's strip: the hour
    before the activity started to the hour after it ended"""
    start = datetime.fromisoformat(str(start_local)[:19])
    end = start + timedelta(seconds=duration_s or 0)
    first = start.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    last = end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return first, last


def fetch_weather(lat, lon, start_local, duration_s, today=None, get=requests.get):
    """Open-Meteo's values for the activity's hour, plus `hours` across it,
    or None if it has no temperature for that hour. Network errors are raised"""
    hour = weather_hour(start_local, duration_s)
    first, last = hours_window(start_local, duration_s)
    source = _source_for(hour, today or date.today())
    resp = get(ARCHIVE_URL if source == 'historical' else FORECAST_URL, params={
        'latitude': lat, 'longitude': lon,
        'start_date': first.date().isoformat(), 'end_date': last.date().isoformat(),
        'hourly': ','.join(HOURLY), 'timezone': 'auto',
    }, timeout=15)
    resp.raise_for_status()
    hourly = resp.json().get('hourly') or {}
    times = hourly.get('time', [])
    try:
        i = times.index(hour.strftime('%Y-%m-%dT%H:%M'))
    except ValueError:
        return None

    def value(name, at=None):
        series = hourly.get(name) or []
        at = i if at is None else at
        return series[at] if at < len(series) else None

    if value('temperature_2m') is None:
        return None
    code = value('weather_code')
    direction = value('wind_direction_10m')
    window = (first.strftime('%Y-%m-%dT%H:%M'), last.strftime('%Y-%m-%dT%H:%M'))
    hours = [
        {'time': t, **{key: value(name, j) for name, key in HOUR_KEYS.items()}}
        for j, t in enumerate(times)
        if window[0] <= t <= window[1] and value('temperature_2m', j) is not None
    ]
    return {
        'temperature_c': value('temperature_2m'),
        'apparent_temperature_c': value('apparent_temperature'),
        'humidity_pct': value('relative_humidity_2m'),
        'wind_speed_kmh': value('wind_speed_10m'),
        'wind_direction_deg': round(direction) if direction is not None else None,
        'precipitation_mm': value('precipitation'),
        'weather_code': code,
        'conditions': WMO_CODES.get(code),
        'observed_at': hour,
        'source': source,
        'hours': hours,
    }


def _gps_activities(garmin_db_path):
    conn = sqlite3.connect(f'file:{garmin_db_path}?mode=ro', uri=True, timeout=30)
    try:
        return conn.execute("""
            SELECT activity_id, start_time_local, duration_seconds, start_latitude, start_longitude
            FROM activity
            WHERE start_latitude IS NOT NULL AND start_longitude IS NOT NULL
              AND start_time_local IS NOT NULL
            ORDER BY start_time_local DESC
        """).fetchall()
    finally:
        conn.close()


def enrich_activities(user_id, garmin_db_path, today=None, pause=0.0, get=requests.get) -> int:
    """Fetch weather for each GPS activity with none in app.db yet, or with a
    forecast the archive now covers, or only ERA5's. Returns how many rows
    were written.
    Stops at the first network error, leaving the rest for the next run"""
    if not garmin_db_path.exists():
        return 0
    today = today or date.today()
    db = database.SessionLocal()
    written = 0
    try:
        have = {w.activity_id: w for w in db.query(ActivityWeather).filter_by(user_id=user_id)}
        for activity_id, start_local, duration_s, lat, lon in _gps_activities(garmin_db_path):
            row = have.get(activity_id)
            if row and not (row.source == ERA5_SOURCE or (
                    row.source == 'forecast' and _source_for(row.observed_at, today) == 'historical')):
                continue
            try:
                weather = fetch_weather(lat, lon, start_local, duration_s, today=today, get=get)
            except requests.RequestException as e:
                print(f"Weather: Open-Meteo request failed, stopping for now: {e}")
                break
            if pause:
                time.sleep(pause)
            if not weather:
                continue
            _store(db, row, user_id, activity_id, weather)
            written += 1
        return written
    finally:
        db.close()


def _store(db, row, user_id, activity_id, weather):
    if row is None:
        row = ActivityWeather(user_id=user_id, activity_id=activity_id)
        db.add(row)
    for k, v in weather.items():
        setattr(row, k, v)
    row.fetched_at = datetime.utcnow()
    db.commit()


def ensure_hours(user_id, garmin_db_path, activity_id, today=None, get=None):
    """weather_for an activity being opened, first fetching it if it has no
    row yet, or only one stored before `hours` existed. A network error
    leaves whatever was there"""
    activity_id = int(activity_id)
    db = database.SessionLocal()
    try:
        row = db.query(ActivityWeather).filter_by(user_id=user_id, activity_id=activity_id).first()
        if row is None or row.hours is None:
            activity = _gps_activity(garmin_db_path, activity_id)
            if activity:
                start_local, duration_s, lat, lon = activity
                try:
                    weather = fetch_weather(lat, lon, start_local, duration_s, today=today,
                                            get=get or requests.get)
                except requests.RequestException as e:
                    print(f"Weather: Open-Meteo request failed for {activity_id}: {e}")
                    weather = None
                if weather:
                    _store(db, row, user_id, activity_id, weather)
    finally:
        db.close()
    return weather_for(user_id, activity_id)


def _gps_activity(garmin_db_path, activity_id):
    conn = sqlite3.connect(f'file:{garmin_db_path}?mode=ro', uri=True, timeout=30)
    try:
        return conn.execute("""
            SELECT start_time_local, duration_seconds, start_latitude, start_longitude
            FROM activity
            WHERE activity_id = ? AND start_latitude IS NOT NULL AND start_longitude IS NOT NULL
              AND start_time_local IS NOT NULL
        """, (activity_id,)).fetchone()
    finally:
        conn.close()


def weather_for(user_id, activity_id):
    """An activity's weather from app.db as a dict, or None. `hours` is None
    for rows stored before hours were kept"""
    db = database.SessionLocal()
    try:
        w = db.query(ActivityWeather).filter_by(user_id=user_id, activity_id=int(activity_id)).first()
        if not w:
            return None
        return {
            'hours': w.hours,
            'weather_code': w.weather_code,
            'temperature_c': w.temperature_c,
            'feels_like_c': w.apparent_temperature_c,
            'humidity_pct': w.humidity_pct,
            'wind_speed_kmh': w.wind_speed_kmh,
            'wind_direction_deg': w.wind_direction_deg,
            'precipitation_mm': w.precipitation_mm,
            'conditions': w.conditions,
            'hour': w.observed_at.strftime('%H:%M') if w.observed_at else None,
            'source': 'Open-Meteo',
        }
    finally:
        db.close()
