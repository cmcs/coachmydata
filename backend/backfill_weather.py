"""
Fetch Open-Meteo weather for every GPS activity an athlete has, into app.db.

After each sync the app fills in new activities itself; this does the history
once. It skips activities that already have weather, so it's safe to re-run
(an interrupted run picks up where it stopped). One request per activity,
paced to stay well inside Open-Meteo's free limits.

    python backfill_weather.py --email you@example.com

In production: docker exec -u app -w /app/backend coachmydata-app-1 python backfill_weather.py --email ...
"""
import argparse


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0].strip())
    ap.add_argument('--email', required=True, help='CoachMyData login')
    ap.add_argument('--pause', type=float, default=0.2, help='seconds between requests')
    args = ap.parse_args()

    from database import SessionLocal
    from models import User
    from paths import garmin_db_for
    from weather_enrichment import enrich_activities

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
    count = enrich_activities(user_id, path, pause=args.pause)
    print(f'Stored weather for {count} activities')


if __name__ == '__main__':
    main()
