#!/usr/bin/env python3
"""Make a made-up demo athlete, for screenshots and for trying the app without a
Garmin account.

Writes data-demo/ (app.db plus a garmin.db for demo@example.com): about five
months of running in Richmond Park, a half-marathon goal with a plan in progress,
health data, weather, and one coach chat. Every number is invented; nothing is
copied from a real athlete.

    backend/venv/bin/python scripts/make_demo_data.py          # (re)creates data-demo/

There is no Garmin account behind it, so there's nothing to sync. The image runs
this too, into a folder of its own, when started with DEMO=1 (backend/start.sh):
--password also keeps a sign-in password, for the one-password sign-in.

Then run the app on it (stop ./start first, or use other ports):

    cd backend && DATA_DIR=$PWD/../data-demo FLASK_ENV=development ALLOW_DEV_LOGIN=1 \\
      DEV_LOGIN_EMAIL=demo@example.com DEV_LOGIN_NAME="Sam (demo)" ./venv/bin/python app.py
"""
import argparse
import json
import math
import os
import random
import shutil
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data-demo'
EMAIL = 'demo@example.com'
NAME = 'Sam Rivera'

random.seed(7)
TODAY = date.today()
MONDAY = TODAY - timedelta(days=TODAY.weekday())
PLAN_START = MONDAY - timedelta(weeks=4)          # week 5 of 16 is this week
RACE_DAY = PLAN_START + timedelta(weeks=16, days=-1)  # the Sunday of week 16
HISTORY_START = PLAN_START - timedelta(weeks=16)

# Richmond Park, London: big enough for made-up loops that stay on grass and paths
PARK = (51.4440, -0.2760)


def _setup_env():
    os.environ['DATA_DIR'] = str(OUT)
    os.environ['DATABASE_URL'] = f'sqlite:///{OUT}/app.db'
    os.environ.setdefault('ENCRYPTION_KEY', 'ZGVtby1rZXktbm90LWEtc2VjcmV0LWp1c3QtZGVtbzA=')
    sys.path[:0] = [str(ROOT / 'backend'), str(ROOT / 'garmin-givemydata')]


# ── Routes ────────────────────────────────────────────────────────────────

def _loop(rx_km, ry_km, phase=0.0, wobble=0.04, n=720):
    """A closed loop around the park centre: an ellipse with gentle wobbles"""
    lat0, lon0 = PARK
    pts = []
    for i in range(n + 1):
        t = 2 * math.pi * i / n + phase
        r = 1 + wobble * math.sin(3 * t) + wobble * 0.5 * math.sin(7 * t + 1)
        dx = rx_km * r * math.cos(t)
        dy = ry_km * r * math.sin(t)
        pts.append((lat0 + dy / 111.0, lon0 + dx / (111.0 * math.cos(math.radians(lat0)))))
    return pts


def _dist_km(a, b):
    dy = (a[0] - b[0]) * 111.0
    dx = (a[1] - b[1]) * 111.0 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


ROUTES = [_loop(1.55, 1.25), _loop(1.1, 0.9, 0.8), _loop(1.4, 1.0, 2.1, 0.06)]


def _position(route, km):
    """Where on a (repeated) loop the runner is after km"""
    seg = [_dist_km(route[i], route[i + 1]) for i in range(len(route) - 1)]
    total = sum(seg)
    km %= total
    for i, d in enumerate(seg):
        if km <= d:
            f = km / d if d else 0
            a, b = route[i], route[i + 1]
            return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
        km -= d
    return route[-1]


# ── Sessions ──────────────────────────────────────────────────────────────

EASY, TEMPO, INTERVAL = 5 * 60 + 50, 4 * 60 + 52, 4 * 60 + 22   # s/km


def _pace_profile(kind, km):
    """(pace s/km at each 100 m, warm-up and cool-down included)"""
    steps = int(round(km * 10))
    out = []
    for i in range(steps):
        d = i / 10
        p = EASY + random.uniform(-8, 8)
        if kind == 'tempo' and 2 <= d < km - 1.5:
            p = TEMPO + random.uniform(-5, 5)
        elif kind == 'intervals' and 2 <= d < km - 1.5:
            p = INTERVAL + random.uniform(-6, 6) if (d - 2) % 1.2 < 0.8 else EASY + 40
        elif kind == 'long':
            p = EASY + 10 - min(d, 15) * 1.5 + random.uniform(-6, 6)
        out.append(p)
    return out


def _run(activity_id, start, kind, km, route):
    paces = _pace_profile(kind, km)
    hr_base = 141 if kind == 'long' else 138
    t = 0.0
    trackpoints = []
    hr = 105.0
    for i, p in enumerate(paces):
        target = hr_base + (EASY - p) * 0.4 + i * 0.02     # ~162 at threshold, ~173 in intervals
        for _ in range(2):           # a point every 50 m
            hr += (target - hr) * 0.35
            lat, lon = _position(route, (i + 0.5 * _) / 10)
            t += p / 20
            trackpoints.append((t, lat, lon, i * 100 + (_ + 1) * 50, 1000 / p, round(hr)))
    duration = t
    avg_hr = round(sum(tp[5] for tp in trackpoints) / len(trackpoints))
    splits = []
    for k in range(int(math.ceil(km))):
        chunk = paces[k * 10:(k + 1) * 10]
        dist = len(chunk) * 100
        dur = sum(chunk) / 10
        hrs = [tp[5] for tp in trackpoints[k * 20:(k + 1) * 20]]
        splits.append((k + 1, dist, dur, dist / dur, round(sum(hrs) / len(hrs)), max(hrs)))
    return {
        'activity_id': activity_id, 'start': start, 'kind': kind, 'km': km,
        'duration': duration, 'avg_hr': avg_hr, 'max_hr': max(tp[5] for tp in trackpoints),
        'trackpoints': trackpoints, 'splits': splits,
        'start_ll': trackpoints[0][1:3], 'end_ll': trackpoints[-1][1:3],
    }


NAMES = {'easy': 'Richmond Park Easy Run', 'long': 'Richmond Park Long Run',
         'tempo': 'Richmond Park Tempo', 'intervals': 'Richmond Park Intervals'}

# A week of the plan: (weekday, kind, km in week 1); rest days left out
WEEK = [(1, 'intervals', 8.0), (2, 'easy', 7.0), (3, 'tempo', 9.0), (5, 'easy', 6.0), (6, 'long', 14.0)]


def _week_km(week):
    """Planned distance multiplier for plan week 1..16 (cut back every 4th)"""
    if week % 4 == 0:
        return 0.8
    return 1 + 0.05 * (week - (week // 4))


def _sessions():
    """Every run: (date, kind, km), history then the plan up to yesterday"""
    out = []
    day = HISTORY_START
    while day < PLAN_START:
        wk = (day - HISTORY_START).days // 7
        for wd, kind, km in [(1, 'easy', 7), (3, 'tempo', 8), (5, 'easy', 6), (6, 'long', 11)]:
            d = day + timedelta(days=wd)
            out.append((d, kind, round(km * (0.85 + 0.01 * wk) + random.uniform(-0.6, 0.6), 1)))
        day += timedelta(weeks=1)
    for week in range(1, 17):
        for wd, kind, km in WEEK:
            d = PLAN_START + timedelta(weeks=week - 1, days=wd)
            if d >= TODAY:
                continue
            if (d - PLAN_START).days == 23:     # one easy run skipped: a busy Wednesday
                continue
            out.append((d, kind, round(km * _week_km(week) + random.uniform(-0.3, 0.3), 1)))
    return out


# ── garmin.db ─────────────────────────────────────────────────────────────

def make_garmin_db(path):
    from garmin_mcp.db import init_db
    conn = sqlite3.connect(path)
    init_db(conn)
    c = conn.cursor()

    runs = []
    aid = 21000000000
    for i, (d, kind, km) in enumerate(_sessions()):
        aid += random.randint(80, 400)
        hour = 12 if d.weekday() < 5 else 9
        start = datetime(d.year, d.month, d.day, hour, random.randint(0, 40))
        runs.append(_run(aid, start, kind, km, ROUTES[i % len(ROUTES)]))

    for r in runs:
        start, dur = r['start'], r['duration']
        gmt = start  # London in winter: local == UTC
        c.execute(
            'INSERT INTO activity (activity_id, activity_name, activity_type, activity_type_id, parent_type_id,'
            ' start_time_local, start_time_gmt, duration_seconds, elapsed_duration_seconds, moving_duration_seconds,'
            ' distance_meters, calories, average_hr, max_hr, average_speed, max_speed, aerobic_training_effect,'
            ' anaerobic_training_effect, avg_cadence, training_load, start_latitude, start_longitude,'
            ' end_latitude, end_longitude, location_name, lap_count, manufacturer, raw_json)'
            ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (r['activity_id'], NAMES[r['kind']], 'running', 1, 17,
             start.strftime('%Y-%m-%d %H:%M:%S'), gmt.strftime('%Y-%m-%d %H:%M:%S'), dur, dur + 20, dur,
             r['km'] * 1000, round(r['km'] * 68), r['avg_hr'], r['max_hr'], r['km'] * 1000 / dur,
             1000 / (INTERVAL - 20), {'easy': 2.8, 'long': 3.6, 'tempo': 3.9, 'intervals': 3.4}[r['kind']],
             {'easy': 0.2, 'long': 0.6, 'tempo': 1.4, 'intervals': 2.6}[r['kind']], 168,
             round(r['km'] * {'easy': 9, 'long': 11, 'tempo': 15, 'intervals': 16}[r['kind']]),
             *r['start_ll'], *r['end_ll'], 'Richmond Park', len(r['splits']), 'GARMIN', '{}'))
        t0 = gmt.timestamp()
        c.executemany(
            'INSERT INTO activity_trackpoints (activity_id, seq, timestamp_utc, latitude, longitude, altitude_m,'
            ' distance_m, speed_mps, heart_rate_bpm, cadence) VALUES (?,?,?,?,?,?,?,?,?,?)',
            [(r['activity_id'], i, datetime.utcfromtimestamp(t0 + tp[0]).strftime('%Y-%m-%dT%H:%M:%S'),
              tp[1], tp[2], None, tp[3], tp[4], tp[5], 84) for i, tp in enumerate(r['trackpoints'])])
        c.executemany(
            'INSERT INTO activity_splits (activity_id, split_number, distance_meters, duration_seconds,'
            ' average_speed, average_hr, max_hr, raw_json) VALUES (?,?,?,?,?,?,?,?)',
            [(r['activity_id'], *s, '{}') for s in r['splits']])

    # A walk and a strength session most weeks, so load and strength views have something
    day, n = HISTORY_START, 0
    while day < TODAY:
        n += 1
        walk = day + timedelta(days=4)
        if walk < TODAY:
            km = round(random.uniform(3, 6), 1)
            c.execute('INSERT INTO activity (activity_id, activity_name, activity_type, activity_type_id,'
                      ' start_time_local, start_time_gmt, duration_seconds, distance_meters, average_hr,'
                      ' location_name, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                      (22000000000 + n, 'Walk', 'walking', 9, f'{walk} 13:10:00', f'{walk} 13:10:00',
                       km * 720, km * 1000, 96, 'Richmond', '{}'))
        gym = day
        if gym < TODAY:
            c.execute('INSERT INTO activity (activity_id, activity_name, activity_type, activity_type_id,'
                      ' start_time_local, start_time_gmt, duration_seconds, average_hr, raw_json)'
                      ' VALUES (?,?,?,?,?,?,?,?,?)',
                      (23000000000 + n, 'Strength', 'strength_training', 13, f'{gym} 07:30:00',
                       f'{gym} 07:30:00', 1800, 104, '{}'))
        day += timedelta(weeks=1)

    # Daily health, from the start of the history to today
    day = HISTORY_START - timedelta(days=30)
    rhr, hrv = 52.0, 58.0
    vo2 = 49.0
    while day <= TODAY:
        ds = day.isoformat()
        rhr += (51 - rhr) * 0.1 + random.uniform(-1.2, 1.2)
        hrv += (60 - hrv) * 0.15 + random.uniform(-5, 5)
        sleep_s = int(random.gauss(7.3, 0.5) * 3600)
        score = max(55, min(94, int(78 + (sleep_s / 3600 - 7.3) * 12 + random.uniform(-6, 6))))
        c.execute('INSERT INTO heart_rate (calendar_date, resting_hr, min_hr, max_hr, raw_json) VALUES (?,?,?,?,?)',
                  (ds, round(rhr), round(rhr) - 4, 165, '{}'))
        c.execute('INSERT INTO steps (calendar_date, total_steps, goal, raw_json) VALUES (?,?,?,?)',
                  (ds, random.randint(7000, 16000) if day < TODAY else 6400, 10000, '{}'))
        c.execute('INSERT INTO sleep (calendar_date, sleep_time_seconds, deep_sleep_seconds, light_sleep_seconds,'
                  ' rem_sleep_seconds, awake_sleep_seconds, average_hr_sleep, resting_heart_rate,'
                  ' sleep_score_overall, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?)',
                  (ds, sleep_s, int(sleep_s * .18), int(sleep_s * .55), int(sleep_s * .22), 900,
                   round(rhr) + 4, round(rhr), score,
                   json.dumps({'dailySleepDTO': {'avgHeartRate': round(rhr) + 4}})))
        status = 'BALANCED' if hrv > 50 else 'UNBALANCED'
        c.execute('INSERT INTO hrv (calendar_date, weekly_avg, last_night, last_night_avg, status,'
                  ' baseline_low, baseline_upper, raw_json) VALUES (?,?,?,?,?,?,?,?)',
                  (ds, 59, round(hrv), round(hrv), status, 51, 68, '{}'))
        ready = max(25, min(95, int(55 + (hrv - 58) * 1.5 + (score - 78) * 0.8 + random.uniform(-8, 8))))
        level = 'HIGH' if ready >= 75 else 'MODERATE' if ready >= 50 else 'LOW'
        c.execute('INSERT INTO training_readiness (calendar_date, score, level, raw_json) VALUES (?,?,?,?)',
                  (ds, ready, level, '{}'))
        bb_high = random.randint(70, 98)
        c.execute('INSERT INTO body_battery (calendar_date, charged, drained, highest, lowest, most_recent,'
                  ' at_wake, raw_json) VALUES (?,?,?,?,?,?,?,?)',
                  (ds, bb_high - 20, bb_high - 15, bb_high, random.randint(10, 30),
                   bb_high - 12 if day == TODAY else random.randint(15, 35), bb_high, '{}'))
        weeks_in = max(0, (day - HISTORY_START).days / 7)
        acute = 320 + weeks_in * 9 + random.uniform(-40, 40)
        chronic = 300 + weeks_in * 8
        c.execute('INSERT INTO training_status (calendar_date, status, acute_load, chronic_load, raw_json)'
                  ' VALUES (?,?,?,?,?)',
                  (ds, 'PRODUCTIVE', round(acute), round(chronic),
                   json.dumps({'mostRecentTrainingLoadBalance': {}, 'acuteTrainingLoadDTO': {
                       'acwrPercent': round(acute / chronic * 100), 'minTrainingLoadChronic': round(chronic * .8),
                       'maxTrainingLoadChronic': round(chronic * 1.5), 'dailyTrainingLoadAcute': round(acute),
                       'dailyTrainingLoadChronic': round(chronic)}})))
        c.execute('INSERT INTO daily_summary (calendar_date, total_steps, bmr_kilocalories, active_kilocalories,'
                  ' resting_heart_rate, raw_json) VALUES (?,?,?,?,?,?)',
                  (ds, 11000, 1720, random.randint(450, 1100), round(rhr), '{}'))
        vo2 += 0.012
        if day.weekday() == 6:
            c.execute('INSERT INTO vo2max (calendar_date, sport, value, raw_json) VALUES (?,?,?,?)',
                      (ds, 'running', round(vo2), '{}'))
            f = 49 / vo2
            c.execute('INSERT INTO race_predictions (calendar_date, time_5k, time_10k, time_half_marathon,'
                      ' time_marathon, raw_json) VALUES (?,?,?,?,?,?)',
                      (ds, int(1350 * f), int(2830 * f), int(6290 * f), int(13300 * f), '{}'))
        if day.weekday() == 0:
            c.execute('INSERT INTO weight (timestamp, calendar_date, weight, raw_json) VALUES (?,?,?,?)',
                      (int(datetime(day.year, day.month, day.day, 7).timestamp() * 1000), ds, round(72.5 - weeks_in * 0.05 + random.uniform(-0.4, 0.4), 1) * 1000, '{}'))
        day += timedelta(days=1)

    zones = {'trainingMethod': 'HR_MAX', 'restingHeartRateUsed': 51, 'zone1Floor': 94, 'zone2Floor': 113,
             'zone3Floor': 131, 'zone4Floor': 150, 'zone5Floor': 169, 'maxHeartRateUsed': 188}
    for i, sport in enumerate(['DEFAULT', 'RUNNING']):
        c.execute('INSERT INTO hr_zones (id, raw_json) VALUES (?,?)', (i + 1, json.dumps({**zones, 'sport': sport})))

    # Personal records: the fastest of each from the history, by Garmin's pr_type codes
    best = runs[len(runs) // 2]
    for pr_type, name, secs in [(3, '5K', 1342), (4, '10K', 2815), (5, 'Half Marathon', 6377)]:
        c.execute('INSERT INTO personal_record (id, display_name, activity_type, pr_type, value, pr_date,'
                  ' activity_id, raw_json) VALUES (?,?,?,?,?,?,?,?)',
                  (pr_type, name, 'running', pr_type, secs, best['start'].strftime('%Y-%m-%d'),
                   best['activity_id'], '{}'))
    c.execute("INSERT INTO user_profile (key, raw_json) VALUES ('personal_info', ?)",
              (json.dumps({'userInfo': {'birthDate': '1988-04-12', 'genderType': 'FEMALE', 'age': 38}}),))
    conn.commit()
    conn.close()
    return runs


# ── app.db ────────────────────────────────────────────────────────────────

def _fmt_pace(s_per_km):
    return f'{int(s_per_km // 60)}:{int(s_per_km % 60):02d}/km'


def _fmt_dur(s):
    s = int(s)
    return f'{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}' if s >= 3600 else f'{s // 60}:{s % 60:02d}'


def _usage(output_tokens, cost):
    return {'mode': 'standard', 'usage': {'model': 'claude-sonnet-5-6', 'input_tokens': 12,
                                          'output_tokens': output_tokens, 'cache_read_tokens': 28400,
                                          'cache_write_tokens': 3900, 'cost_usd': cost}}


def _rework_week(db, plan, week):
    """The change agreed in the demo chat: away Tuesday and Wednesday, so the easy
    run moves to Monday and the intervals are dropped. Returns km before and after"""
    from models import TrainingWorkout
    from plan_handler import apply_reschedule

    def workouts():
        return {w.day_of_week: w for w in
                db.query(TrainingWorkout).filter_by(plan_id=plan.id, week_number=week)}

    days = workouts()
    before = sum(w.distance_km for w in days.values())
    apply_reschedule(db, plan, plan.user_id, [
        {'action': 'move', 'workout_id': days[2].id, 'week': week, 'day': 0},
        {'action': 'move', 'workout_id': days[0].id, 'week': week, 'day': 2, 'note': 'Away for work'},
        {'action': 'modify', 'workout_id': days[1].id, 'type': 'rest', 'description': 'Rest day',
         'distance_km': 0, 'target_pace': '', 'note': 'Away for work'},
    ], 'Away for work Tuesday and Wednesday')
    return before, sum(w.distance_km for w in workouts().values())


def make_app_db(runs, garmin_dir, rhr_by_day):
    subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=ROOT / 'backend',
                   check=True, capture_output=True)
    from database import SessionLocal
    from models import (User, UserSettings, AthleteProfile, Goal, TrainingPlan, TrainingWorkout,
                        Conversation, Message, ActivityWeather, ActivityElevation, StarredActivity)
    db = SessionLocal()
    # An admin, so a visitor can add their own API key and talk to the coach
    user = User(email=EMAIL, name=NAME, is_admin=True, last_login=datetime.utcnow())
    db.add(user)
    db.flush()
    # Not a real encrypted password: the app counts the account as set up, and a
    # Sync stops at decrypting it instead of signing in to Garmin as demo@example.com
    db.add(UserSettings(user_id=user.id, garmin_email=EMAIL, garmin_data_dir=str(garmin_dir),
                        garmin_password_encrypted='demo-no-garmin-account'))
    db.add(AthleteProfile(
        user_id=user.id, date_of_birth='1988-04-12', gender='female', weight_kg=72.0, height_cm=171,
        resting_hr=51, max_hr=188, lt_hr_low=162, lt_hr_high=168,
        easy_pace_low='5:40/km', easy_pace_high='6:10/km', tempo_pace_low='4:50/km', tempo_pace_high='5:00/km',
        interval_pace_low='4:15/km', interval_pace_high='4:25/km', max_run_days_per_week=5,
        preferred_long_run_day='sunday',
        race_history_json=[{'distance': 'Half', 'time': '1:46:17', 'date': (HISTORY_START - timedelta(days=60)).isoformat()},
                           {'distance': '10K', 'time': '46:55', 'date': (HISTORY_START + timedelta(days=40)).isoformat()}],
        equipment_json=[{'item': 'dumbbells', 'label': 'Dumbbells', 'note': '2-12 kg'},
                        {'item': 'resistance_band', 'label': 'Resistance band', 'note': ''}],
        notes='Runs at lunchtime on weekdays, longer on Sunday mornings.'))

    goal = Goal(user_id=user.id, name='Spring Half Marathon', race_distance='half',
                race_date=datetime.combine(RACE_DAY, datetime.min.time()), target_time_seconds=6300,
                notes='First race since moving; would love to go under 1:45.',
                created_at=datetime.combine(PLAN_START, datetime.min.time()) + timedelta(hours=7))
    db.add(goal)
    db.flush()
    plan = TrainingPlan(
        user_id=user.id, goal_id=goal.id, name='Half Marathon: sub-1:45', total_weeks=16,
        # made on the Monday it starts: the app snaps start_date to the Monday after created_at
        created_at=datetime.combine(PLAN_START, datetime.min.time()) + timedelta(hours=8),
        start_date=datetime.combine(PLAN_START, datetime.min.time()),
        end_date=datetime.combine(RACE_DAY, datetime.min.time()),
        race_date=datetime.combine(RACE_DAY, datetime.min.time()), phase_type='race-specific',
        description='Sixteen weeks from a steady 35 km base to race day: aerobic volume first, '
                    'threshold work from week 5, half-marathon pace in the long runs from week 9, '
                    'a cut-back week every fourth week and a two-week taper.',
        rationale='Your recent 10K (46:55) and steady easy-run heart rate put 1:45 within reach.')
    db.add(plan)
    db.flush()

    by_date = {r['start'].date(): r for r in runs}
    descriptions = {
        'intervals': ('6 × 800 m at 4:20/km, 400 m jog between', '4:15-4:25/km'),
        'easy': ('Easy run, conversational', '5:40-6:10/km'),
        'tempo': ('Tempo: the middle kilometres at threshold', '4:50-5:00/km'),
        'long': ('Long run, the last 3 km at half-marathon pace', '5:30-5:50/km'),
    }
    for week in range(1, 17):
        days = {wd: (kind, km) for wd, kind, km in WEEK}
        for wd in range(7):
            d = PLAN_START + timedelta(weeks=week - 1, days=wd)
            if wd not in days:
                db.add(TrainingWorkout(plan_id=plan.id, week_number=week, day_of_week=wd, workout_type='rest',
                                       description='Rest day', distance_km=0, target_pace=''))
                continue
            kind, km = days[wd]
            km = round(km * _week_km(week) * (0.7 if week >= 15 else 1), 1)     # two-week taper
            desc, pace = descriptions[kind]
            if kind == 'intervals':     # fewer reps in the shorter weeks, so they fit the distance
                reps = 3 if week == 16 else 4 if week % 4 == 0 else 6
                desc = desc.replace('6 ×', f'{reps} ×')
            if d == RACE_DAY:
                kind, km, desc, pace = 'long', 21.1, 'Race day: Spring Half Marathon', '4:58/km'
            w = TrainingWorkout(plan_id=plan.id, week_number=week, day_of_week=wd, workout_type=kind,
                                description=desc, distance_km=km, target_pace=pace)
            run = by_date.get(d)
            if run:
                w.completed, w.completed_at = True, run['start'] + timedelta(seconds=run['duration'])
                w.actual_activity_id = str(run['activity_id'])
                w.actual_distance_km = run['km']
                w.actual_avg_pace = _fmt_pace(run['duration'] / run['km'])
                w.actual_avg_hr = run['avg_hr']
                w.actual_duration = _fmt_dur(run['duration'])
            elif d < TODAY:
                w.skipped, w.skipped_reason = True, 'Late meeting at work'
            db.add(w)
    db.flush()
    next_week = (TODAY - PLAN_START).days // 7 + 2
    planned_km, changed_km = _rework_week(db, plan, next_week)

    for r in runs:
        start = r['start']
        hours = []
        for h in range(-1, int(r['duration'] // 3600) + 2):
            t = start.replace(minute=0) + timedelta(hours=h)
            temp = 7 + 4 * math.sin((t.hour - 9) / 24 * 2 * math.pi) + random.uniform(-1, 1)
            hours.append({'time': t.strftime('%Y-%m-%dT%H:00'), 'temp_c': round(temp, 1),
                          'feels_c': round(temp - 2.5, 1), 'humidity': random.randint(70, 90),
                          'wind_kmh': round(random.uniform(6, 22), 1), 'wind_dir': random.choice([210, 230, 250, 270]),
                          'gust_kmh': round(random.uniform(20, 38), 1),
                          'precip_mm': random.choice([0, 0, 0, 0.2, 0.6]), 'code': random.choice([1, 2, 3, 3, 61])})
        mid = hours[1]
        db.add(ActivityWeather(user_id=user.id, activity_id=str(r['activity_id']), temperature_c=mid['temp_c'],
                               apparent_temperature_c=mid['feels_c'], humidity_pct=mid['humidity'],
                               wind_speed_kmh=mid['wind_kmh'], wind_direction_deg=mid['wind_dir'],
                               precipitation_mm=mid['precip_mm'], weather_code=mid['code'],
                               conditions='Overcast' if mid['code'] == 3 else 'Partly cloudy',
                               observed_at=start, source='historical', fetched_at=datetime.utcnow(),
                               hours=hours))
        db.add(ActivityElevation(user_id=user.id, activity_id=str(r['activity_id']),
                                 gain_m=round(r['km'] * 6.5), loss_m=round(r['km'] * 6.5), min_m=12, max_m=56,
                                 samples=int(r['km'] * 20), source='copernicus90', fetched_at=datetime.utcnow()))
    best = [r for r in runs if r['kind'] == 'tempo'][-6]
    db.add(StarredActivity(user_id=user.id, activity_id=str(best['activity_id'])))

    last_tempo = [r for r in runs if r['kind'] == 'tempo'][-1]
    conv = Conversation(user_id=user.id, title='Tempo and race pace',
                        started_at=datetime.utcnow() - timedelta(minutes=20),
                        last_message_at=datetime.utcnow() - timedelta(minutes=11))
    db.add(conv)
    db.flush()
    # Every figure in the reply comes from the demo data above
    tempo_splits = [sp for sp in last_tempo['splits'] if sp[0] > 2 and sp[0] <= last_tempo['km'] - 1.5]
    pace = _fmt_pace(sum(sp[2] for sp in tempo_splits) / len(tempo_splits))
    tempo_hr = round(sum(sp[4] for sp in tempo_splits) / len(tempo_splits))
    last_long = [r for r in runs if r['kind'] == 'long'][-1]
    long_finish = _fmt_pace(last_long['splits'][-2][2])
    weeks_out = (RACE_DAY - TODAY).days // 7
    this_week = (TODAY - PLAN_START).days // 7 + 1
    sunday_km = round(dict((wd, km) for wd, _, km in WEEK)[6] * _week_km(this_week), 1)
    resting = round(sum(rhr_by_day[-7:]) / 7)
    cut_back = (this_week - 1) % 4 == 0   # last week was a cut-back week
    db.add(Message(conversation_id=conv.id, user_id=user.id, role='user',
                   timestamp=datetime.utcnow() - timedelta(minutes=20),
                   content="How did Thursday's tempo go? Am I still on track for 1:45?"))
    db.add(Message(
        conversation_id=conv.id, user_id=user.id, role='assistant',
        timestamp=datetime.utcnow() - timedelta(minutes=18),
        content=("*An example chat, written for this demo.*\n\n"
                 f"Thursday went well. Your {len(tempo_splits)} threshold kilometres averaged **{pace}**, "
                 f"inside the 4:50-5:00 target, with your heart rate around {tempo_hr} and no drift upwards "
                 "at the end. That's a controlled effort, not a forced one.\n\n"
                 "On 1:45 (4:58/km):\n"
                 "- Your threshold pace is already a little faster than race pace, which is where it "
                 f"should be {weeks_out} weeks out.\n"
                 f"- Sunday's long run finished at {long_finish}"
                 f"{' in a cut-back week' if cut_back else ''}; the race-pace finishes start in week 9.\n"
                 f"- HRV has stayed balanced and your resting heart rate is steady at {resting}, so "
                 "you're absorbing the training.\n\n"
                 f"So yes, on track. This week {'steps back up' if cut_back else 'builds a little more'}"
                 " in volume: keep the easy days "
                 f"genuinely easy (5:50/km or slower) so you arrive at Sunday's {sunday_km} km fresh."),
        meta=_usage(610, 0.0204)))

    wk = {wd: round(km * _week_km(next_week), 1) for wd, _, km in WEEK}
    for minutes, role, content, meta in [
        (14, 'user', "I'm away for work next Tuesday and Wednesday and won't be able to run. Can you sort the week out?",
         None),
        (13, 'assistant',
         "Yes. Here's what I'd do with next week:\n\n"
         "| Day | Now | Proposed |\n|---|---|---|\n"
         f"| Mon | Rest | **Easy {wk[2]} km** |\n"
         f"| Tue | Intervals {wk[1]} km | **Away** |\n"
         f"| Wed | Easy {wk[2]} km | **Away** |\n"
         f"| Thu | Tempo {wk[3]} km | Tempo {wk[3]} km |\n"
         "| Fri | Rest | Rest |\n"
         f"| Sat | Easy {wk[5]} km | Easy {wk[5]} km |\n"
         f"| Sun | Long {wk[6]} km | Long {wk[6]} km |\n"
         f"| **Total** | **{planned_km:.1f} km** | **{changed_km:.1f} km** |\n\n"
         "I'd drop the intervals rather than move them. Squeezed in after the trip they'd sit next to Thursday's "
         "tempo or Sunday's long run, and for a half marathon those two matter more. One lighter week won't "
         "cost you anything.\n\nShall I make the change?", _usage(540, 0.0187)),
        (12, 'user', 'Yes please', None),
        (11, 'assistant',
         f"Done. Monday is now an easy {wk[2]} km, Tuesday and Wednesday are clear, and the rest of the week stays as "
         "it was. Keep Monday gentle, as it's the day after your long run. Have a good trip.", _usage(160, 0.0092)),
    ]:
        db.add(Message(conversation_id=conv.id, user_id=user.id, role=role, content=content, meta=meta,
                       timestamp=datetime.utcnow() - timedelta(minutes=minutes)))
    db.commit()
    db.close()


def main():
    global OUT
    parser = argparse.ArgumentParser(description='Make a made-up demo athlete')
    parser.add_argument('--out', type=Path, default=OUT, help='folder to (re)create (default: data-demo)')
    parser.add_argument('--password', help='also set this as the sign-in password')
    args = parser.parse_args()
    OUT = args.out.resolve()
    if OUT.exists() and any(OUT.iterdir()) and not (OUT / 'garmin' / EMAIL).exists():
        parser.error(f"{OUT} isn't a demo folder, so it won't be replaced")
    if OUT.exists():
        shutil.rmtree(OUT)
    garmin_dir = OUT / 'garmin' / EMAIL
    garmin_dir.mkdir(parents=True)
    _setup_env()
    runs = make_garmin_db(garmin_dir / 'garmin.db')
    g = sqlite3.connect(garmin_dir / 'garmin.db')
    rhr = [r for (r,) in g.execute('SELECT resting_hr FROM heart_rate ORDER BY calendar_date')]
    g.close()
    make_app_db(runs, garmin_dir, rhr)
    if args.password:
        from password_login import password_file
        from werkzeug.security import generate_password_hash
        password_file().write_text(generate_password_hash(args.password))
    km = sum(r['km'] for r in runs)
    print(f'{OUT}: {len(runs)} runs, {km:.0f} km, plan week {(TODAY - PLAN_START).days // 7 + 1} of 16')


if __name__ == '__main__':
    main()
