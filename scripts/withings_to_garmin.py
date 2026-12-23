"""
Copy weight, body composition and blood pressure from a Withings data export
into Garmin Connect.

Uses the same browser session as sync (GarminConnectAPI), so no separate
Garmin login. Readings Garmin already has are skipped, so it is safe to re-run
on a newer export.

    set -a; . ./.env.dev; set +a
    backend/venv/bin/python scripts/withings_to_garmin.py ~/Downloads/data_CMC_*.zip \
        --email you@example.com --limit 3 --dry-run

The export's weight.csv and bp.csv dates are UTC (signal.csv carries the same
cuff readings with an offset).
"""
import argparse
import base64
import csv
import io
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'backend'))

from garminconnect.fit import FitEncoderWeight  # noqa: E402

LOCAL_TZ = ZoneInfo('Europe/Dublin')
WEIGHTS_PER_FIT = 100

_UPLOAD_SCRIPT = """
var callback = arguments[arguments.length - 1];
var url = arguments[0], csrf = arguments[1], b64 = arguments[2], name = arguments[3];
(async function() {
    try {
        var bytes = Uint8Array.from(atob(b64), function(c) { return c.charCodeAt(0); });
        var form = new FormData();
        form.append('file', new Blob([bytes], {type: 'application/octet-stream'}), name);
        var resp = await fetch(url, {
            method: 'POST',
            credentials: 'include',
            headers: {'connect-csrf-token': csrf || '', 'NK': 'NT', 'Accept': 'application/json'},
            body: form
        });
        var text = await resp.text();
        var data = null;
        try { data = JSON.parse(text); } catch(e) { data = text; }
        return {ok: resp.ok, status: resp.status, data: data};
    } catch(e) { return {ok: false, error: String(e)}; }
})().then(callback).catch(function(e){ callback({ok: false, error: String(e)}); });
"""


def _utc(s):
    return datetime.strptime(s, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)


def _num(s):
    return float(s) if s not in ('', None) else None


def read_export(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        def rows(name):
            return list(csv.DictReader(io.TextIOWrapper(z.open(name), encoding='utf-8')))
        weight_rows, bp_rows = rows('weight.csv'), rows('bp.csv')

    weights = []
    for r in weight_rows:
        kg = _num(r['Weight (kg)'])
        if not kg:
            continue
        fat, water = _num(r['Fat mass (kg)']), _num(r['Hydration (kg)'])
        weights.append({
            'at': _utc(r['Date']),
            'weight': kg,
            'percent_fat': round(fat / kg * 100, 2) if fat else None,
            'percent_hydration': round(water / kg * 100, 2) if water else None,
            'bone_mass': _num(r['Bone mass (kg)']),
            'muscle_mass': _num(r['Muscle mass (kg)']),
        })

    # A few rows are heart rate only, with no cuff reading.
    bps = [{
        'at': _utc(r['Date']),
        'systolic': int(r['Systolic']),
        'diastolic': int(r['Diastolic']),
        'pulse': int(r['Heart rate']) if r['Heart rate'] else None,
        'notes': r['Comments'] or '',
    } for r in bp_rows if r['Systolic'] and r['Diastolic']]

    return (sorted(weights, key=lambda w: w['at'], reverse=True),
            sorted(bps, key=lambda b: b['at'], reverse=True))


def _minute(dt):
    return dt.astimezone(timezone.utc).replace(second=0, microsecond=0)


def _walk(obj, key):
    """Every value stored under `key`, anywhere in a JSON response."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                yield v
            else:
                yield from _walk(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v, key)


def _year_ranges(oldest, newest):
    start = oldest.date()
    while start <= newest.date():
        end = min(start + timedelta(days=364), newest.date())
        yield start.isoformat(), end.isoformat()
        start = end + timedelta(days=1)


def existing_weights(client, oldest, newest):
    found = set()
    for start, end in _year_ranges(oldest, newest):
        data = client.api_fetch(f'/gc-api/weight-service/weight/range/{start}/{end}?includeAll=true')
        for ms in _walk(data, 'timestampGMT'):
            if isinstance(ms, (int, float)):
                found.add(_minute(datetime.fromtimestamp(ms / 1000, timezone.utc)))
    return found


def existing_bps(client, oldest, newest):
    found = set()
    for start, end in _year_ranges(oldest, newest):
        data = client.api_fetch(f'/gc-api/bloodpressure-service/bloodpressure/range/{start}/{end}?includeAll=true')
        for s in _walk(data, 'measurementTimestampGMT'):
            if isinstance(s, str):
                found.add(_minute(datetime.fromisoformat(s[:19]).replace(tzinfo=timezone.utc)))
    return found


def weight_fit(batch):
    fit = FitEncoderWeight()
    fit.write_file_info()
    fit.write_file_creator()
    # Epoch floats, not datetimes: the encoder reads a datetime as local time.
    fit.write_device_info(batch[0]['at'].timestamp())
    for w in batch:
        fit.write_weight_scale(
            w['at'].timestamp(), weight=w['weight'], percent_fat=w['percent_fat'],
            percent_hydration=w['percent_hydration'], bone_mass=w['bone_mass'],
            muscle_mass=w['muscle_mass'])
    fit.finish()
    return fit.getvalue()


def upload_weights(client, weights):
    for i in range(0, len(weights), WEIGHTS_PER_FIT):
        batch = weights[i:i + WEIGHTS_PER_FIT]
        client._ensure_on_garmin()
        result = client._driver.execute_async_script(
            _UPLOAD_SCRIPT, '/gc-api/upload-service/upload/.fit', client._ensure_csrf(),
            base64.b64encode(weight_fit(batch)).decode(), f'withings_weight_{i}.fit')
        if not result or not result.get('ok'):
            raise SystemExit(f'Weight upload failed at batch {i}: {result}')
        print(f'  weights {i + 1}-{i + len(batch)} uploaded (HTTP {result["status"]})')
        time.sleep(2)


def upload_bps(client, bps):
    for n, b in enumerate(bps, 1):
        local = b['at'].astimezone(LOCAL_TZ)
        body = {
            'measurementTimestampLocal': local.strftime('%Y-%m-%dT%H:%M:%S.00'),
            'measurementTimestampGMT': b['at'].strftime('%Y-%m-%dT%H:%M:%S.00'),
            'systolic': b['systolic'],
            'diastolic': b['diastolic'],
            'sourceType': 'MANUAL',
            'notes': b['notes'],
        }
        if b['pulse']:
            body['pulse'] = b['pulse']
        result = client._api_write('/gc-api/bloodpressure-service/bloodpressure', body)
        if not result or not result.get('ok'):
            raise SystemExit(f'Blood pressure upload failed at {local}: {result}')
        if n % 50 == 0 or n == len(bps):
            print(f'  {n}/{len(bps)} blood pressure readings uploaded')
        time.sleep(0.5)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('export', help='Withings export zip')
    ap.add_argument('--email', required=True, help='CoachMyData login whose Garmin account to use')
    ap.add_argument('--only', choices=['weight', 'bp'], help='upload just one kind')
    ap.add_argument('--limit', type=int, help='only the N most recent readings of each kind')
    ap.add_argument('--dry-run', action='store_true', help='show what would be uploaded, upload nothing')
    args = ap.parse_args()

    weights, bps = read_export(args.export)
    if args.only == 'bp':
        weights = []
    if args.only == 'weight':
        bps = []
    if args.limit:
        weights, bps = weights[:args.limit], bps[:args.limit]
    print(f'Export: {len(weights)} weigh-ins, {len(bps)} blood pressure readings')

    from database import SessionLocal
    from garmin_connect_api import GarminConnectAPI
    from models import User, UserSettings
    from crypto import decrypt_password
    from paths import garmin_dir_for

    db = SessionLocal()
    user = db.query(User).filter(User.email == args.email).first()
    settings = user and db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
    if not settings or not settings.garmin_password_encrypted:
        raise SystemExit(f'No Garmin credentials for {args.email} in {db.bind.url}')

    data_dir = garmin_dir_for(args.email)
    client = GarminConnectAPI(
        email=settings.garmin_email,
        password=decrypt_password(settings.garmin_password_encrypted),
        profile_dir=data_dir / 'browser_profile',
        headless=True,
        session_file=data_dir / 'garmin_session.json',
    )
    try:
        if not client.login():
            raise SystemExit('Garmin login failed')

        if weights:
            have = existing_weights(client, weights[-1]['at'], weights[0]['at'])
            weights = [w for w in weights if _minute(w['at']) not in have]
        if bps:
            have = existing_bps(client, bps[-1]['at'], bps[0]['at'])
            bps = [b for b in bps if _minute(b['at']) not in have]
        print(f'New to Garmin: {len(weights)} weigh-ins, {len(bps)} blood pressure readings')

        if args.dry_run:
            for w in weights[:10]:
                print('  weight', w['at'].astimezone(LOCAL_TZ), w['weight'], 'kg',
                      f"fat {w['percent_fat']}%" if w['percent_fat'] else '')
            for b in bps[:10]:
                print('  bp    ', b['at'].astimezone(LOCAL_TZ), f"{b['systolic']}/{b['diastolic']}",
                      f"pulse {b['pulse']}" if b['pulse'] else '')
            return

        if weights:
            # Oldest first, so Garmin's "latest weight" ends up the newest one.
            upload_weights(client, weights[::-1])
        if bps:
            upload_bps(client, bps[::-1])
        print('Done')
    finally:
        client.close()
        db.close()


if __name__ == '__main__':
    main()
