#!/usr/bin/env python
"""Rebuild training plans so every workout carries structured steps.

Existing plans predate the ``structured_steps`` column, so Send to Watch falls
back to regex-parsing their descriptions — the approximate path this column was
added to replace. This rewrites each plan from today onward.

Completed sessions are left alone. Their linked Garmin activity, AI feedback and
actual metrics live on the workout row, so replacing those rows would delete the
athlete's training history to fix a forward-looking problem.

Usage, from the backend directory:

    python regen_plans.py                 # dry run — show what would change
    python regen_plans.py --commit        # actually do it
    python regen_plans.py --plan <id>     # one plan only
    python regen_plans.py --from 2026-10-01

In Docker:

    docker compose exec app python /app/backend/regen_plans.py --commit
"""
import argparse
import sys
from datetime import datetime

from database import SessionLocal
from models import User, UserSettings, TrainingPlan, TrainingWorkout
from plan_generator import PlanGenerator
from garmin_workout import normalize_steps

DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


def _plans_to_process(db, plan_id=None):
    q = db.query(TrainingPlan).filter(TrainingPlan.goal_id.isnot(None))
    if plan_id:
        q = q.filter(TrainingPlan.id == plan_id)
    else:
        q = q.filter(TrainingPlan.status == 'active')
    return q.order_by(TrainingPlan.created_at.desc()).all()


def _coverage(db, plan_id):
    """How many of a plan's non-rest workouts already have usable steps."""
    workouts = db.query(TrainingWorkout).filter(
        TrainingWorkout.plan_id == plan_id,
        TrainingWorkout.workout_type != 'rest',
    ).all()
    good = sum(1 for w in workouts if normalize_steps(w.structured_steps))
    return good, len(workouts)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--commit', action='store_true',
                        help='Write changes. Without this, nothing is modified.')
    parser.add_argument('--plan', help='Regenerate one plan by id (default: all active plans)')
    parser.add_argument('--from', dest='from_date',
                        help='Rebuild from this date instead of today (YYYY-MM-DD)')
    args = parser.parse_args()

    from_date = (datetime.strptime(args.from_date, '%Y-%m-%d').date()
                 if args.from_date else datetime.now().date())

    db = SessionLocal()
    try:
        plans = _plans_to_process(db, args.plan)
        if not plans:
            print('No plans to process.')
            return 0

        print(f"{'APPLYING' if args.commit else 'DRY RUN'} — rebuilding from {from_date}\n")

        jobs = []
        for plan in plans:
            user = db.query(User).filter(User.id == plan.user_id).first()
            settings = db.query(UserSettings).filter(
                UserSettings.user_id == plan.user_id).first()
            if not user or not settings:
                print(f"  ! {plan.name}: no user settings, skipping")
                continue

            generator = PlanGenerator(user, settings)
            preview = generator.preview_regeneration(plan.id, from_date)
            good, total = _coverage(db, plan.id)

            print(f"  {plan.name}  [{plan.id}]")
            print(f"    structured steps today : {good}/{total} non-rest workouts")
            print(f"    rebuilding from        : week {preview['from_week']}, "
                  f"{DAYS[preview['from_day']]}")
            print(f"    keeping                : {preview['keeping']} workouts "
                  f"({preview['completed']} completed)")
            print(f"    replacing              : {len(preview['replacing'])} workouts")
            for w in preview['replacing'][:5]:
                print(f"        wk{w['week']} {DAYS[w['day']]} {w['type']} "
                      f"{w['distance_km'] or 0:.1f}km")
            if len(preview['replacing']) > 5:
                print(f"        … and {len(preview['replacing']) - 5} more")
            print()

            jobs.append((plan, generator, preview))

        if not args.commit:
            print('Nothing written. Re-run with --commit to apply.')
            return 0

        for plan, generator, _ in jobs:
            print(f"  Regenerating {plan.name} …")
            replaced, kept = generator.regenerate_from(plan.id, from_date)
            # regenerate_from writes through its own session, so drop anything
            # this one has cached before counting.
            db.expire_all()
            good, total = _coverage(db, plan.id)
            print(f"    replaced {replaced}, kept {kept}")
            print(f"    structured steps now: {good}/{total} non-rest workouts")
            if good < total:
                # The whole point of the exercise — say so rather than let it pass.
                print(f"    ! {total - good} workout(s) came back without usable steps "
                      f"and will still use the description fallback")

        print('\nDone.')
        return 0

    finally:
        db.close()


if __name__ == '__main__':
    sys.exit(main())
