"""
Pull an athlete's whole weight and blood pressure history from Garmin Connect
into their garmin.db.

A regular sync only fetches the days since the last one, so readings added to
Garmin with past dates (scripts/withings_to_garmin.py) never arrive. Run this
after such a backfill. It writes the same rows a sync would, through
garmin-givemydata's own upserts, so re-running it or a later sync can't
duplicate anything.

    python backfill_body_metrics.py --email you@example.com [--since 2012-01-01]

In production: docker exec -u app -w /app/backend coachmydata-app-1 python backfill_body_metrics.py --email ...
"""
import argparse
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

_garmin_dir = Path(__file__).parent.parent / 'garmin-givemydata'
if str(_garmin_dir) not in sys.path:
    sys.path.insert(0, str(_garmin_dir))


def _year_ranges(since, until):
    start = since
    while start <= until:
        end = min(start + timedelta(days=364), until)
        yield start.isoformat(), end.isoformat()
        start = end + timedelta(days=1)


def _bp_measurements(data):
    for day in (data or {}).get('measurementSummaries') or []:
        yield from day.get('measurements') or []


def backfill(client, conn, since, until):
    """Fetch weight and BP year by year and upsert them. Returns (weights, bps)."""
    from garmin_mcp.db import _extract_weight_records, upsert_blood_pressure, upsert_weight

    weights = bps = 0
    for start, end in _year_ranges(since, until):
        data = client.api_fetch(f'/gc-api/weight-service/weight/range/{start}/{end}?includeAll=true')
        for rec in _extract_weight_records(data):
            upsert_weight(conn, rec)
            weights += 1
        data = client.api_fetch(f'/gc-api/bloodpressure-service/bloodpressure/range/{start}/{end}?includeAll=true')
        # The table holds one reading per day: oldest first, so a day keeps its last reading.
        for rec in sorted(_bp_measurements(data), key=lambda m: m.get('measurementTimestampGMT') or ''):
            upsert_blood_pressure(conn, rec)
            bps += 1
        conn.commit()
    return weights, bps


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--email', required=True, help='CoachMyData login')
    ap.add_argument('--since', default='2010-01-01', help='earliest date to fetch (YYYY-MM-DD)')
    args = ap.parse_args()

    from crypto import decrypt_password
    from database import SessionLocal
    from garmin_connect_api import GarminConnectAPI
    from models import User, UserSettings
    from paths import garmin_db_for, garmin_dir_for

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.email).first()
        settings = user and db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings or not settings.garmin_password_encrypted:
            raise SystemExit(f'No Garmin credentials for {args.email}')
        password = decrypt_password(settings.garmin_password_encrypted)
        garmin_email = settings.garmin_email
    finally:
        db.close()

    data_dir = garmin_dir_for(args.email)
    client = GarminConnectAPI(
        email=garmin_email,
        password=password,
        profile_dir=data_dir / 'browser_profile',
        headless=True,
        session_file=data_dir / 'garmin_session.json',
    )
    conn = sqlite3.connect(str(garmin_db_for(args.email)), timeout=30)
    try:
        if not client.login():
            raise SystemExit('Garmin login failed')
        weights, bps = backfill(client, conn, date.fromisoformat(args.since), date.today())
        print(f'Stored {weights} weigh-ins and {bps} blood pressure readings')
    finally:
        conn.close()
        client.close()


if __name__ == '__main__':
    main()
