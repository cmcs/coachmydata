"""
Work out terrain climb and descent for every GPS activity an athlete has, into app.db.

After each sync the app fills in new activities itself; this does the history
once, newest first. Open-Meteo counts every route point as one call (600 a
minute, 5,000 an hour, 10,000 a day on the free tier; a run is ~150 points),
so a long history takes days: it paces itself to ~7,000 points a day, which
leaves the rest of the daily quota for the weather lookups after each sync, and
waits out a rate limit rather than stopping. It skips activities that already
have a figure, so it's safe to stop and re-run.

    python backfill_elevation.py --email you@example.com

In production, left running in the background:
    docker exec -u app -d -w /app/backend coachmydata-app-1 sh -c 'python backfill_elevation.py --email ... >> /app/data/backfill_elevation.log 2>&1'
"""
import argparse


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0].strip())
    ap.add_argument('--email', required=True, help='CoachMyData login')
    ap.add_argument('--per-point', type=float, default=12.4,
                    help='seconds slept per point looked up (12.4 = ~7,000 a day)')
    args = ap.parse_args()

    from database import SessionLocal
    from models import User
    from paths import garmin_db_for
    from terrain_elevation import enrich_activities

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.email).first()
        if not user:
            raise SystemExit(f'No user {args.email}')
        user_id = user.id
    finally:
        db.close()

    path = garmin_db_for(args.email)
    if not path.exists():
        raise SystemExit(f'No garmin.db for {args.email}')
    count = enrich_activities(user_id, path, per_point=args.per_point, wait_on_limit=True)
    print(f'Stored terrain elevation for {count} activities')


if __name__ == '__main__':
    main()
