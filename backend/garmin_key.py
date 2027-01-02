"""
Sync through Garmin's own API with the athlete's personal key: no browser, so it
takes seconds. It has activities, FIT files, daily figures, sleep, HRV, VO2 max,
weight and heart rate zones, but not training readiness, training status, race
predictions, blood pressure or gear, and it can't send workouts: those need the
Garmin password (garmin_sync.py).

Everything is saved through garmin-givemydata's own functions, so garmin.db holds
the same rows whichever way they came. Laps and strength sets are the exception:
they're read from the FIT file (garmin_fit.py) and marked `source: fit`, and the
browser sync's replace them (drop_superseded).

https://developer.garmin.com/gc-developer-program/personal/personal-api/
"""
import base64
import hashlib
import json
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests

import garmin_fit
from errors import UserError

# Make garmin-givemydata importable from the backend
_garmin_dir = Path(__file__).parent.parent / 'garmin-givemydata'
if str(_garmin_dir) not in sys.path:
    sys.path.insert(0, str(_garmin_dir))

BASE = 'https://personal.connectapi.garmin.com'
TOKEN_PATH = '/personalapitoken-service/personal-api/personal-api-key/token'
TIMEOUT = 30  # seconds, per request
CHUNK_DAYS = 28  # the shortest limit Garmin sets on a range of days
# Activities are listed again for this long, as garmin-givemydata does, for
# changes made in Garmin Connect afterwards
RECENT_DAYS = 7

_tokens = {}  # sha256 of the key -> (access token, when it expires). Never saved


class GarminKeyError(UserError):
    """The message is for the athlete"""


class KeyRefused(GarminKeyError):
    def __init__(self):
        super().__init__("Garmin didn't accept your key. It may have expired or been deleted: "
                         'create a new one in Garmin Connect and add it in Settings.')


class WrongAccount(GarminKeyError):
    def __init__(self):
        super().__init__('This key is for a different Garmin account than the one your data comes from. '
                         'Create one while signed in to that account.')


class RateLimited(GarminKeyError):
    def __init__(self):
        super().__init__('Garmin is limiting requests from your key. Try again later.')


def _expiry(token):
    """When a token expires, from the token itself"""
    payload = token.split('.')[1]
    return json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))['exp']


def _token(key, fresh=False):
    """Garmin's 24-hour access token for a key"""
    name = hashlib.sha256(key.encode()).hexdigest()
    saved = _tokens.get(name)
    if saved and not fresh and saved[1] > time.time() + 300:
        return saved[0]
    response = requests.post(BASE + TOKEN_PATH, timeout=TIMEOUT,
                             headers={'Authorization': f'ApiKey {key}', 'Accept': '*/*'})
    if response.status_code in (401, 403):
        _tokens.pop(name, None)
        raise KeyRefused()
    if response.status_code == 429:
        raise RateLimited()
    response.raise_for_status()
    token = response.text.strip()
    _tokens[name] = (token, _expiry(token))
    return token


def check(key, display_name=None):
    """Raise KeyRefused if Garmin refuses the key, or WrongAccount if it isn't for
    the account with this display name (None: nothing synced yet to compare)"""
    _token(key, fresh=True)
    if display_name:
        profile = Client(key).get('/userprofile-service/userprofile/settings') or {}
        if not profile.get('displayName'):
            raise RuntimeError('no display name in the profile')
        if profile['displayName'] != display_name:
            raise WrongAccount()


class Client:
    def __init__(self, key):
        self.key = key
        self.session = requests.Session()

    def _get(self, path, accept, params):
        for fresh in (False, True):
            response = self.session.get(BASE + path, params=params, timeout=TIMEOUT, headers={
                'Authorization': f'Bearer {_token(self.key, fresh)}', 'Accept': accept})
            if response.status_code != 401:  # the token was revoked: once more with a new one
                break
        if response.status_code == 401:
            raise KeyRefused()
        if response.status_code == 429:
            raise RateLimited()
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response

    def get(self, path, **params):
        """The JSON at a path, or None when Garmin has nothing there"""
        response = self._get(path, 'application/json', params)
        return response.json() if response is not None and response.content else None

    def download(self, activity_id):
        """An activity's original file, zipped, or None (one typed in by hand)"""
        response = self._get(f'/download-service/files/activity/{activity_id}',
                             'application/zip, application/x-zip-compressed, application/octet-stream', {})
        return response.content if response is not None and response.content else None


def _fit_name(activity):
    """garmin-givemydata's name for the file, so it isn't downloaded twice"""
    name = ''.join(c if c.isalnum() or c in '-_ ' else '' for c in activity.get('activityName') or '')
    name = name.strip().replace(' ', '_')
    day = (activity.get('startTimeLocal') or '')[:10] or activity['activityId']
    return f"{day}_{activity['activityId']}{'_' + name if activity.get('activityName') else ''}.zip"


def _save_activity(client, conn, fit_dir, activity):
    """A new activity's details, FIT file, laps, strength sets and GPS points"""
    from garmin_mcp.db import record_fit_parse, save_to_db
    from garmin_mcp.parse_activity_files import parse_trackpoints_from_fit_archive

    aid = activity['activityId']
    save_to_db(conn, 'activity_details', client.get(f'/activity-service/activity/{aid}'), cal_date=str(aid))
    zones = [{'zoneNumber': n, 'secsInZone': activity[f'hrTimeInZone_{n}']}
             for n in range(1, 6) if activity.get(f'hrTimeInZone_{n}') is not None]
    save_to_db(conn, 'activity_hr_zones', {'heartRateZones': zones} if zones else None, cal_date=str(aid))

    path = fit_dir / _fit_name(activity)
    if not path.exists():
        archive = client.download(aid)
        if archive is None:
            return
        part = path.with_suffix('.part')
        part.write_bytes(archive)
        os.replace(part, path)
    laps, sets = garmin_fit.read(path.read_bytes())
    save_to_db(conn, 'activity_splits', {'lapDTOs': laps} if laps else None, cal_date=str(aid))
    save_to_db(conn, 'activity_exercise_sets', {'exerciseSets': sets} if sets else None, cal_date=str(aid))
    _, points = parse_trackpoints_from_fit_archive(path)
    saved = save_to_db(conn, 'activity_trackpoints', points, cal_date=str(aid)) if points else 0
    record_fit_parse(conn, path.name, aid, 'ingested' if saved else 'skipped', saved)
    conn.commit()


def _activities(client, start, end):
    found = []
    while True:
        page = client.get('/activitylist-service/activities/search/activities', start=len(found), limit=100,
                          startDate=start.isoformat(), endDate=end.isoformat()) or []
        found += page
        if len(page) < 100:
            return found


def sync(key, data_dir, days=None, details_again=False, progress=lambda message: None):
    """Fetch into <data_dir>/garmin.db: `days` back, or since the last day saved.

    details_again: also fetch recent activities' details again, for changes made
    in Garmin Connect. The browser sync does that when there is one.
    """
    from garmin_mcp.db import get_connection, init_db, save_to_db

    client = Client(key)
    today = date.today()
    data_dir = Path(data_dir)
    fit_dir = data_dir / 'fit'
    fit_dir.mkdir(parents=True, exist_ok=True)
    conn = get_connection(str(data_dir / 'garmin.db'))
    try:
        init_db(conn)
        last = conn.execute('SELECT MAX(calendar_date) FROM daily_summary').fetchone()[0]
        if days or not last:
            start = today - timedelta(days=days or 90)
        else:
            start = min(date.fromisoformat(last), today) - timedelta(days=1)

        progress('Fetching activities...')
        activities = _activities(client, min(start, today - timedelta(days=RECENT_DAYS)), today)
        save_to_db(conn, 'activities', activities)
        have = {r[0] for r in conn.execute('SELECT activity_id FROM activity_splits UNION '
                                           'SELECT activity_id FROM fit_files WHERE activity_id IS NOT NULL')}
        for activity in activities:
            aid = activity['activityId']
            if aid not in have:
                _save_activity(client, conn, fit_dir, activity)
            elif details_again:
                save_to_db(conn, 'activity_details', client.get(f'/activity-service/activity/{aid}'), cal_date=str(aid))

        progress('Fetching sleep, HRV and daily figures...')
        save_to_db(conn, 'hr_zones', client.get('/biometric-service/heartRateZones/v2'))
        first = start
        while first <= today:
            until = min(first + timedelta(days=CHUNK_DAYS - 1), today)
            span = f'{first.isoformat()}/{until.isoformat()}'
            save_to_db(conn, 'hrv_daily', client.get(f'/hrv-service/hrv/daily/{span}'))
            save_to_db(conn, 'vo2max_trend', client.get(f'/metrics-service/metrics/maxmet/daily/{span}'))
            save_to_db(conn, 'weight_range_rest', client.get(f'/weight-service/weight/range/{span}', includeAll='true'))
            for steps in client.get(f'/usersummary-service/stats/steps/daily/{span}') or []:
                save_to_db(conn, 'steps', steps, cal_date=steps.get('calendarDate'))
            first = until + timedelta(days=1)
        # Oldest first, and the day's summary last: the next sync starts from the
        # newest one, so stopping half way leaves no gap
        for n in range((today - start).days + 1):
            day = (start + timedelta(days=n)).isoformat()
            save_to_db(conn, 'sleep', client.get('/sleep-service/sleep/dailySleep', date=day), cal_date=day)
            save_to_db(conn, 'heart_rate', client.get('/wellness-service/wellness/dailyHeartRate', date=day),
                       cal_date=day)
            save_to_db(conn, 'daily_summary', client.get('/usersummary-service/usersummary/daily', calendarDate=day),
                       cal_date=day)
    finally:
        conn.close()


def drop_superseded(data_dir):
    """Once the browser sync has an activity's laps or sets, remove what's left of
    the FIT file's: it can have more of them, when the athlete has since corrected
    the session in Garmin Connect"""
    from garmin_mcp.db import get_connection
    conn = get_connection(str(Path(data_dir) / 'garmin.db'))
    try:
        for table in ('activity_splits', 'activity_exercise_sets'):
            conn.execute(f"""DELETE FROM {table} WHERE json_extract(raw_json, '$.source') = 'fit'
                AND activity_id IN (SELECT activity_id FROM {table}
                                    WHERE json_extract(raw_json, '$.source') IS NULL)""")
        conn.commit()
    finally:
        conn.close()
