"""
Nutrition — what the athlete ate against what Garmin says they burned, the
weight trend, and the safety rails around a fat-loss deficit

Food is logged in the app (food_entries in app.db; Garmin's own food log needs
Connect+). Expenditure is Garmin's resting + active calories from
daily_summary; today's row is a partial day, so today is "so far" and only
finished days count towards the energy balance. A day with no food logged is
"not logged", never 0 kcal, so gaps can't pass for fasting.

Coaching decisions (how big a deficit, carbs around key sessions, protein)
belong to the coach. This module only enforces the rails: a target is never
below the floor, a deficit never fast enough to lose more than ~0.7 kg or 1%
of body weight a week, and the recovery guardrail says when to pause. The
Nutrition tab and the coach's nutrition tools both read this, so they can
never disagree.
"""
import csv
import io
import sqlite3
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta

from body_metrics import daily_weights
from models import Food, FoodEntry, Goal, NutritionTarget
from optional_session import EASY_TYPES, planned_session
from recovery_trends import recovery_trends

MEALS = ('breakfast', 'lunch', 'dinner', 'snack', 'supplement')
SOURCES = ('manual', 'ai_estimate', 'label')
# Read by the model, from a description or a photo: keep its confidence
MODEL_SOURCES = ('ai_estimate', 'label')
NUTRIENTS = ('calories', 'protein', 'fat', 'carbs', 'fiber', 'sugar', 'saturated_fat', 'sodium')
ITEM_FIELDS = ('food_name', 'brand_name', 'serving_qty', 'serving_unit') + NUTRIENTS

# ── The rails, all in one place ─────────────────────────────────────────
KCAL_PER_KG = 7700
TRAINING_DAY_FLOOR = 1800      # never a target below this, nor below Garmin's BMR
REST_DAY_FLOOR = 1600          # low-intake warning on a rest day
MAX_LOSS_KG_PER_WEEK = 0.7
MAX_LOSS_FRACTION_PER_WEEK = 0.01
GUARD_LOW_HRV = ('LOW', 'UNBALANCED', 'POOR')
GUARD_HRV_NIGHTS = 3           # this many low/unbalanced nights in a row
GUARD_RHR_RISE = 3             # bpm above the previous 7 nights' average
GUARD_SLEEP_SCORE = 60
GUARD_SLEEP_NIGHTS = 4         # of the last 7
ROLLING_MIN_DAYS = 4           # a 7-day average needs 4 logged days
TREND_MIN_DAYS = 21            # weight rate / ETA / observed maintenance
TREND_WINDOW = 28


class TargetError(ValueError):
    """A target the rails won't allow. Nothing has been written."""


def _d(value):
    return value if isinstance(value, date) else datetime.strptime(str(value)[:10], '%Y-%m-%d').date()


def _r(v, places=0):
    if v is None:
        return None
    v = round(v, places)
    return int(v) if places == 0 else v


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _rows(conn, sql, params=()):
    if conn is None:
        return []
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []


def _days(start, end):
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


# ── Entries ─────────────────────────────────────────────────────────────

def _num(v):
    if v in (None, ''):
        return None
    v = float(v)
    if v < 0:
        raise ValueError('Nutrient values cannot be negative')
    return v


def clean_item(raw):
    """One item's food_entries fields, checked. Calories are required."""
    name = (raw.get('food_name') or raw.get('name') or '').strip()
    if not name:
        raise ValueError('Every item needs a name')
    item = {'food_name': name[:200],
            'brand_name': (raw.get('brand_name') or '').strip()[:120] or None,
            'serving_unit': (raw.get('serving_unit') or '').strip()[:40] or None,
            'serving_qty': _num(raw.get('serving_qty'))}
    for n in NUTRIENTS:
        item[n] = _num(raw.get(n))
    if item['calories'] is None:
        raise ValueError(f'"{name}" needs calories')
    return item


def entry_dict(e):
    out = {'id': e.id, 'calendar_date': e.calendar_date, 'meal_time': e.meal_time,
           'logged_at': e.logged_at.isoformat() if e.logged_at else None,
           'source': e.source, 'confidence': e.confidence, 'estimate': (e.confidence or 0) < 1,
           'group_id': e.group_id, 'food_id': e.food_id, 'amount': e.amount,
           'amount_unit': e.amount_unit, 'meal_id': e.meal_id}
    for f in ITEM_FIELDS:
        out[f] = getattr(e, f)
    return out


def add_items(db, user_id, items, calendar_date, meal_time, source='manual', meal_id=None):
    """Save items as one meal (they share a group_id). An item can be an
    ingredient from the library ({food_id, qty, portion}, scaled here) or
    carry its own figures and source (an estimate, a label reading), else it
    takes `source`. Items the model estimated or read keep its confidence;
    everything else is exact (1.0). Commits."""
    from food_library import resolve
    if meal_time not in MEALS:
        raise ValueError(f'meal_time must be one of {", ".join(MEALS)}')
    items = [resolve(db, user_id, raw) for raw in items or []]
    for s in {source, *(raw.get('source') or source for raw in items)}:
        if s not in SOURCES:
            raise ValueError(f'source must be one of {", ".join(SOURCES)}')
    if not items:
        raise ValueError('Nothing to log')
    day = _d(calendar_date).isoformat()
    group = uuid.uuid4().hex[:12]
    now = datetime.now()
    entries = []
    for i, raw in enumerate(items):
        item = clean_item(raw)
        item_source = raw.get('source') or source
        confidence = 1.0
        if item_source in MODEL_SOURCES:
            confidence = max(0.0, min(float(raw.get('confidence') or 0.5), 0.99))
        # A microsecond apart, so a meal lists its items in the order given
        e = FoodEntry(user_id=user_id, calendar_date=day, meal_time=meal_time, source=item_source,
                      confidence=confidence, group_id=group, meal_id=meal_id,
                      food_id=raw.get('food_id'), amount=raw.get('amount'), amount_unit=raw.get('amount_unit'),
                      logged_at=now + timedelta(microseconds=i), **item)
        db.add(e)
        entries.append(e)
    db.commit()
    return entries


def owned_entry(db, user_id, entry_id):
    return db.query(FoodEntry).filter(FoodEntry.id == entry_id, FoodEntry.user_id == user_id).first()


def update_entry(db, user_id, entry_id, fields):
    """Edit one entry. Editing an estimate's food or numbers makes it the
    athlete's own figures: source manual, confidence 1. An entry logged from
    an ingredient can instead take a new amount ({qty, portion}), scaled from
    the ingredient. Commits."""
    from food_library import food_item, owned_food
    e = owned_entry(db, user_id, entry_id)
    if not e:
        raise LookupError('Entry not found')
    if 'qty' in fields:
        food = owned_food(db, user_id, e.food_id) if e.food_id else None
        if not food:
            raise ValueError('Only an entry logged from an ingredient can change amount this way')
        item = food_item(food, fields['qty'], fields.get('portion'))
        for f in ITEM_FIELDS + ('source', 'confidence', 'amount', 'amount_unit'):
            if f in item:
                setattr(e, f, item[f])
    if 'meal_time' in fields:
        if fields['meal_time'] not in MEALS:
            raise ValueError(f'meal_time must be one of {", ".join(MEALS)}')
        e.meal_time = fields['meal_time']
    if 'calendar_date' in fields:
        e.calendar_date = _d(fields['calendar_date']).isoformat()
    changed = {f: fields[f] for f in ITEM_FIELDS if f in fields}
    if changed:
        item = clean_item({**{f: getattr(e, f) for f in ITEM_FIELDS}, **changed})
        for f, v in item.items():
            setattr(e, f, v)
        if e.source in MODEL_SOURCES:
            e.source, e.confidence = 'manual', 1.0
    db.commit()
    return e


def delete_entry(db, user_id, entry_id, whole_meal=False):
    """Delete one entry, or every entry logged with it. Returns how many. Commits."""
    e = owned_entry(db, user_id, entry_id)
    if not e:
        raise LookupError('Entry not found')
    q = db.query(FoodEntry).filter(FoodEntry.user_id == user_id)
    q = q.filter(FoodEntry.group_id == e.group_id) if whole_meal and e.group_id else q.filter(FoodEntry.id == e.id)
    n = q.delete(synchronize_session=False)
    db.commit()
    return n


def entries_between(db, user_id, start, end):
    return (db.query(FoodEntry)
            .filter(FoodEntry.user_id == user_id,
                    FoodEntry.calendar_date >= _d(start).isoformat(),
                    FoodEntry.calendar_date <= _d(end).isoformat())
            .order_by(FoodEntry.calendar_date, FoodEntry.logged_at, FoodEntry.id)
            .all())


def repeat_meal(db, user_id, meal_time, from_date, to_date):
    """Copy a day's meal (e.g. yesterday's breakfast) to another day, figures,
    source and confidence as they were. Commits."""
    src = [e for e in entries_between(db, user_id, from_date, from_date) if e.meal_time == meal_time]
    if not src:
        raise LookupError(f'No {meal_time} logged on {_d(from_date).isoformat()}')
    group = uuid.uuid4().hex[:12]
    now = datetime.now()
    copies = []
    for i, e in enumerate(src):
        c = FoodEntry(user_id=user_id, calendar_date=_d(to_date).isoformat(), meal_time=meal_time,
                      source=e.source, confidence=e.confidence, group_id=group,
                      logged_at=now + timedelta(microseconds=i),
                      food_id=e.food_id, amount=e.amount, amount_unit=e.amount_unit, meal_id=e.meal_id,
                      **{f: getattr(e, f) for f in ITEM_FIELDS})
        db.add(c)
        copies.append(c)
    db.commit()
    return copies


def _totals(entries):
    t = {n: 0.0 for n in NUTRIENTS}
    estimated = 0.0
    for e in entries:
        for n in NUTRIENTS:
            t[n] += getattr(e, n) or 0
        if (e.confidence or 0) < 1:
            estimated += e.calories or 0
    out = {n: _r(t[n], 1) for n in NUTRIENTS}
    out['calories'] = _r(t['calories'])
    out['estimated_share'] = round(estimated / t['calories'], 2) if t['calories'] else 0
    return out


def _logged(entries):
    """A day counts as logged once it has food, not just a creatine scoop"""
    return any(e.meal_time != 'supplement' for e in entries)


def export_csv(db, user_id):
    out = io.StringIO()
    cols = ('calendar_date', 'meal_time', 'logged_at') + ITEM_FIELDS + (
        'source', 'confidence', 'group_id', 'food_id', 'amount', 'amount_unit', 'meal_id')
    w = csv.writer(out)
    w.writerow(cols)
    for e in (db.query(FoodEntry).filter(FoodEntry.user_id == user_id)
              .order_by(FoodEntry.calendar_date, FoodEntry.logged_at).all()):
        row = entry_dict(e)
        w.writerow([row[c] if row[c] is not None else '' for c in cols])
    return out.getvalue()


# ── Garmin: expenditure and training ────────────────────────────────────

def expenditure_by_day(conn, start, end, today):
    """{date: {bmr, active, total, complete}} from daily_summary. Today's
    total is projected: a full day's BMR (the 7-day average) plus active so far.
    So is an earlier day whose BMR is well short of a full day's (synced part
    way through and not since), so it can't pass for a day of 800 kcal."""
    rows = _rows(conn, """
        SELECT calendar_date, bmr_kilocalories, active_kilocalories FROM daily_summary
        WHERE calendar_date BETWEEN ? AND ?
    """, ((start - timedelta(days=7)).isoformat(), end.isoformat()))
    raw = {_d(d): (b, a) for d, b, a in rows if b}
    out = {}
    for day in _days(start, end):
        if day not in raw or day > today:
            continue
        bmr, active = raw[day]
        full_day = _mean(raw[p][0] for p in _days(day - timedelta(days=7), day - timedelta(days=1)) if p in raw)
        complete = day < today and not (full_day and bmr < full_day * 0.9)
        if not complete:
            bmr = full_day or bmr
        active = active or 0
        out[day] = {'bmr': _r(bmr), 'active': _r(active), 'total': _r(bmr + active), 'complete': complete}
    return out


def bmr_average(conn, today):
    exp = expenditure_by_day(conn, today - timedelta(days=7), today - timedelta(days=1), today)
    return _mean(v['bmr'] for v in exp.values())


def activities_by_day(conn, start, end):
    """{date: [{type, km, minutes}]} from Garmin activities"""
    out = defaultdict(list)
    for t, when, dist, dur in _rows(conn, """
        SELECT activity_type, start_time_local, distance_meters, duration_seconds FROM activity
        WHERE date(start_time_local) BETWEEN ? AND ? ORDER BY start_time_local
    """, (start.isoformat(), end.isoformat())):
        out[_d(when)].append({'type': t, 'km': _r((dist or 0) / 1000, 1), 'minutes': _r((dur or 0) / 60)})
    return out


def _is_race_day(db, user_id, day):
    return db.query(Goal).filter(Goal.user_id == user_id, Goal.status == 'active').filter(
        Goal.race_date >= datetime.combine(day, datetime.min.time()),
        Goal.race_date < datetime.combine(day + timedelta(days=1), datetime.min.time())).first() is not None


def day_training(db, user_id, day, activities):
    """What kind of day it is for fuelling: 'key' (a quality session, long run
    or race on the plan), 'training' (anything else planned or done) or 'rest'."""
    planned = planned_session(db, user_id, day)
    live = planned if planned and not planned.skipped else None
    race = _is_race_day(db, user_id, day)
    if race or (live and live.workout_type not in EASY_TYPES):
        kind = 'key'
    elif (live and live.workout_type != 'rest') or activities:
        kind = 'training'
    else:
        kind = 'rest'
    return {'kind': kind, 'race': race,
            'planned': {'type': planned.workout_type, 'description': planned.description,
                        'distance_km': planned.distance_km, 'skipped': bool(planned.skipped)}
            if planned else None,
            'activities': activities}


# ── Targets and the rails ───────────────────────────────────────────────

TARGET_FIELDS = ('kcal_target', 'protein_g', 'carbs_g', 'fat_g', 'deficit_kcal',
                 'goal_weight_kg', 'target_rate_kg_per_week')


def target_on(db, user_id, day):
    return (db.query(NutritionTarget)
            .filter(NutritionTarget.user_id == user_id,
                    NutritionTarget.effective_date <= _d(day).isoformat())
            .order_by(NutritionTarget.effective_date.desc(), NutritionTarget.created_at.desc(),
                      NutritionTarget.id.desc())
            .first())


def target_dict(t):
    if not t:
        return None
    out = {f: getattr(t, f) for f in TARGET_FIELDS}
    out.update({'effective_date': t.effective_date, 'set_by': t.set_by, 'reason': t.reason})
    return out


def kcal_floor(bmr):
    """The lowest daily target allowed: 1,800 kcal, or Garmin's BMR if higher"""
    return max(TRAINING_DAY_FLOOR, _r(bmr) or 0)


def max_deficit(weight_kg):
    """kcal/day for the fastest loss allowed: 0.7 kg or 1% of body weight a week"""
    kg = MAX_LOSS_KG_PER_WEEK if not weight_kg else min(MAX_LOSS_KG_PER_WEEK, weight_kg * MAX_LOSS_FRACTION_PER_WEEK)
    return _r(kg * KCAL_PER_KG / 7)


def max_loss_per_week(weight_kg):
    return MAX_LOSS_KG_PER_WEEK if not weight_kg else round(
        min(MAX_LOSS_KG_PER_WEEK, weight_kg * MAX_LOSS_FRACTION_PER_WEEK), 2)


def rails(db, conn, user_id, today):
    """The limits any target is checked against, and what they rest on"""
    weight = current_weight(conn, today)
    bmr = bmr_average(conn, today)
    maint = maintenance(db, conn, user_id, today)
    return {'kcal_floor': kcal_floor(bmr), 'bmr_7d': _r(bmr),
            'max_deficit_kcal': max_deficit(weight),
            'max_loss_kg_per_week': max_loss_per_week(weight),
            'weight_kg_7d': weight, 'maintenance_kcal': maint['kcal'], 'maintenance_basis': maint['basis']}


def set_targets(db, conn, user_id, today, fields, set_by='athlete', reason=None, effective_date=None):
    """Save new targets from effective_date (default today). Fields left out
    carry over from the current targets. Raises TargetError, writing nothing,
    when a target breaks the rails. Commits."""
    unknown = set(fields) - set(TARGET_FIELDS)
    if unknown:
        raise TargetError(f'Unknown target fields: {", ".join(sorted(unknown))}')
    current = target_on(db, user_id, effective_date or today)
    merged = {f: getattr(current, f) if current else None for f in TARGET_FIELDS}
    for f, v in fields.items():
        merged[f] = None if v in (None, '') else float(v)
    r = rails(db, conn, user_id, today)

    kcal = merged['kcal_target']
    if kcal is not None and kcal < r['kcal_floor']:
        raise TargetError(f"{_r(kcal)} kcal is below the safe minimum of {r['kcal_floor']} kcal "
                          f"(1,800 kcal or Garmin's BMR of {r['bmr_7d']} kcal, whichever is higher)")
    if merged['deficit_kcal'] is not None and merged['deficit_kcal'] > r['max_deficit_kcal']:
        raise TargetError(f"A {_r(merged['deficit_kcal'])} kcal/day deficit is more than the "
                          f"{r['max_deficit_kcal']} kcal/day cap (losing at most {r['max_loss_kg_per_week']} kg a week)")
    if kcal is not None and r['maintenance_kcal'] and r['maintenance_kcal'] - kcal > r['max_deficit_kcal']:
        raise TargetError(f"{_r(kcal)} kcal is {r['maintenance_kcal'] - _r(kcal)} kcal/day below maintenance "
                          f"({r['maintenance_kcal']} kcal, {r['maintenance_basis']}), more than the "
                          f"{r['max_deficit_kcal']} kcal/day cap")
    rate = merged['target_rate_kg_per_week']
    if rate is not None and abs(rate) > r['max_loss_kg_per_week'] and rate != 0:
        raise TargetError(f"{rate} kg a week is faster than the {r['max_loss_kg_per_week']} kg/week cap")

    t = NutritionTarget(user_id=user_id, effective_date=_d(effective_date or today).isoformat(),
                        set_by=set_by, reason=reason, **merged)
    db.add(t)
    db.commit()
    return t


# ── Weight ──────────────────────────────────────────────────────────────

def _window_mean(weights, day, n):
    vals = [weights[d] for d in _days(day - timedelta(days=n - 1), day) if d in weights]
    return round(sum(vals) / len(vals), 2) if vals else None


def _slope_per_day(points):
    """Least-squares kg/day through [(date, kg)]"""
    if len(points) < 2:
        return None
    x0 = points[0][0]
    xs = [(d - x0).days for d, _ in points]
    ys = [kg for _, kg in points]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    var = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var if var else None


def _weights(conn, start, end):
    return {_d(d): kg for d, kg in daily_weights(conn, start.isoformat(), end.isoformat()).items()} \
        if conn is not None else {}


def current_weight(conn, today):
    """The 7-day average weight, else the last weigh-in in the past month"""
    w = _weights(conn, today - timedelta(days=30), today)
    avg = _window_mean(w, today, 7)
    return avg if avg is not None else (w[max(w)] if w else None)


def weight_rate(conn, today):
    """(kg per week, days spanned, weigh-ins) over the last 4 weeks; the rate is
    None until weigh-ins span 3 weeks, so one heavy morning can't set a trend"""
    w = _weights(conn, today - timedelta(days=TREND_WINDOW - 1), today)
    points = sorted(w.items())
    span = (points[-1][0] - points[0][0]).days if points else 0
    slope = _slope_per_day(points) if span >= TREND_MIN_DAYS and len(points) >= 6 else None
    return (round(slope * 7, 2) if slope is not None else None), span, len(points)


def weight_progress(db, conn, user_id, today, days=60):
    """Weigh-ins with 7- and 14-day averages, the rate, and the ETA to the goal"""
    start = today - timedelta(days=days - 1)
    w = _weights(conn, start - timedelta(days=13), today)
    series = [{'date': d.isoformat(), 'kg': w.get(d), 'avg_7d': _window_mean(w, d, 7),
               'avg_14d': _window_mean(w, d, 14)} for d in _days(start, today)]
    rate, span, n = weight_rate(conn, today)
    current = current_weight(conn, today)
    target = target_on(db, user_id, today)
    goal = target.goal_weight_kg if target else None
    cap = max_loss_per_week(current)
    eta = None
    if goal and current and rate and rate < 0 and current > goal:
        weeks = (current - goal) / -rate
        eta = {'weeks': round(weeks, 1), 'date': (today + timedelta(days=round(weeks * 7))).isoformat()}
    return {
        'as_of': today.isoformat(),
        'weigh_ins': [s for s in series if s['kg'] is not None],
        'series': series,
        'current_kg_7d': current,
        'rate_kg_per_week': rate,
        'trend_days': span,
        'trend_weigh_ins': n,
        'trend_note': None if rate is not None else
        f'Needs weigh-ins spanning {TREND_MIN_DAYS} days (have {span} days, {n} weigh-ins)',
        'goal_weight_kg': goal,
        'eta': eta,
        'max_loss_kg_per_week': cap,
        'losing_too_fast': bool(rate is not None and rate < -cap),
    }


# ── Recovery guardrail ──────────────────────────────────────────────────

def recovery_guardrail(conn, today):
    """Whether recovery markers say to pause any deficit and eat at maintenance:
    HRV low/unbalanced 3 nights running, resting HR more than 3 bpm above the
    previous 7 nights, or sleep score under 60 on 4 of the last 7 nights."""
    nights = recovery_trends(conn, today, days=30)['nights'] if conn is not None else []
    reasons = []

    run, status = 0, None
    for n in reversed(nights):
        if n['hrv_status'] is None:
            continue
        if n['hrv_status'] not in GUARD_LOW_HRV:
            break
        run += 1
        status = status or n['hrv_status']
    if run >= GUARD_HRV_NIGHTS:
        reasons.append(f'HRV {status} for {run} nights running')

    rhr = [(n['date'], n['resting_hr']) for n in nights if n['resting_hr'] is not None]
    rhr_rise = None
    if len(rhr) >= ROLLING_MIN_DAYS + 1:
        latest_day, latest = rhr[-1]
        prior = [v for d, v in rhr[:-1] if _d(d) >= _d(latest_day) - timedelta(days=7)]
        if len(prior) >= ROLLING_MIN_DAYS:
            rhr_rise = round(latest - sum(prior) / len(prior), 1)
            if rhr_rise > GUARD_RHR_RISE:
                reasons.append(f'Resting HR {latest} bpm, {rhr_rise} above the previous week')

    last7 = [n['sleep_score'] for n in nights[-7:] if n['sleep_score'] is not None]
    poor = sum(1 for s in last7 if s < GUARD_SLEEP_SCORE)
    if poor >= GUARD_SLEEP_NIGHTS:
        reasons.append(f'Sleep score under {GUARD_SLEEP_SCORE} on {poor} of the last 7 nights')

    return {'pause_deficit': bool(reasons), 'reasons': reasons,
            'hrv_low_nights': run, 'resting_hr_rise': rhr_rise, 'poor_sleep_nights': poor}


# ── Energy balance ──────────────────────────────────────────────────────

def _intake(db, user_id, start, end):
    by_day = defaultdict(list)
    for e in entries_between(db, user_id, start, end):
        by_day[_d(e.calendar_date)].append(e)
    return by_day


def maintenance(db, conn, user_id, today):
    """Daily maintenance kcal: observed from intake and the weight trend once
    there are 3 weeks of both, else Garmin's average over the last 14 days"""
    obs = observed_maintenance(db, conn, user_id, today)
    if obs['kcal']:
        return {'kcal': obs['kcal'], 'basis': 'observed from intake and weight trend'}
    exp = expenditure_by_day(conn, today - timedelta(days=14), today - timedelta(days=1), today)
    avg = _mean(v['total'] for v in exp.values())
    return {'kcal': _r(avg), 'basis': "Garmin's resting + active, 14-day average" if avg else None}


def observed_maintenance(db, conn, user_id, today):
    """Average intake minus the weight change it produced (kg × 7,700) over
    the last 4 weeks: what maintenance really is, correcting Garmin's estimate"""
    end = today - timedelta(days=1)
    start = end - timedelta(days=TREND_WINDOW - 1)
    intake = _intake(db, user_id, start, end)
    logged = {d: _totals(es)['calories'] for d, es in intake.items() if _logged(es)}
    rate, span, _ = weight_rate(conn, end)
    exp = expenditure_by_day(conn, start, end, today)
    garmin = _mean(exp[d]['total'] for d in logged if d in exp)
    if len(logged) < TREND_MIN_DAYS or rate is None:
        return {'kcal': None, 'logged_days': len(logged), 'garmin_kcal': _r(garmin),
                'note': f'Needs {TREND_MIN_DAYS} logged days and weigh-ins spanning {TREND_MIN_DAYS} days '
                        f'in the last 4 weeks (have {len(logged)} logged days, weigh-ins over {span} days)'}
    kcal = _mean(logged.values()) - rate / 7 * KCAL_PER_KG
    return {'kcal': _r(kcal), 'logged_days': len(logged), 'garmin_kcal': _r(garmin),
            'garmin_minus_observed': _r(garmin - kcal) if garmin else None, 'note': None}


def energy_balance(db, conn, user_id, today, days=14):
    """Day by day: intake, Garmin expenditure, balance (logged, finished days
    only) and its 7-day rolling average, plus the training each day held"""
    start = today - timedelta(days=days - 1)
    intake = _intake(db, user_id, start - timedelta(days=6), today)
    exp = expenditure_by_day(conn, start - timedelta(days=6), today, today)
    acts = activities_by_day(conn, start, today)
    weights = _weights(conn, start - timedelta(days=13), today)

    balances = {}
    for d in _days(start - timedelta(days=6), today):
        es = intake.get(d, [])
        if _logged(es) and d in exp and exp[d]['complete']:
            balances[d] = _totals(es)['calories'] - exp[d]['total']

    rows = []
    for d in _days(start, today):
        es = intake.get(d, [])
        logged = _logged(es)
        window = [balances[p] for p in _days(d - timedelta(days=6), d) if p in balances]
        rows.append({
            'date': d.isoformat(),
            'logged': logged,
            'intake_kcal': _totals(es)['calories'] if logged else None,
            'expenditure_kcal': exp[d]['total'] if d in exp else None,
            'expenditure_complete': exp[d]['complete'] if d in exp else None,
            'balance_kcal': _r(balances.get(d)),
            'balance_7d_kcal': _r(_mean(window)) if len(window) >= ROLLING_MIN_DAYS else None,
            'weight_kg': weights.get(d),
            'weight_7d_kg': _window_mean(weights, d, 7),
            'training': day_training(db, user_id, d, acts.get(d, [])),
        })

    target = target_on(db, user_id, today)
    last7 = [balances[d] for d in _days(today - timedelta(days=7), today - timedelta(days=1)) if d in balances]
    latest_avg = next((r['balance_7d_kcal'] for r in reversed(rows) if r['balance_7d_kcal'] is not None), None)
    return {
        'as_of': today.isoformat(),
        'days': rows,
        'last_7_days': {
            'logged_days': len(last7),
            'balance_kcal': _r(sum(last7)) if last7 else None,
            'target_balance_kcal': _r(-target.deficit_kcal * len(last7)) if target and target.deficit_kcal and last7 else None,
        },
        'balance_7d_kcal': latest_avg,
        'projected_kg_per_week': round(latest_avg * 7 / KCAL_PER_KG, 2) if latest_avg is not None else None,
        'maintenance': maintenance(db, conn, user_id, today),
        'observed_maintenance': observed_maintenance(db, conn, user_id, today),
        'target': target_dict(target),
    }


# ── Summaries ───────────────────────────────────────────────────────────

def nutrition_summary(db, conn, user_id, today, days=7):
    """Intake day by day (kcal, macros, fibre, protein per kg, meal times,
    supplements), averages over logged days, warnings and the guardrail"""
    start = today - timedelta(days=days - 1)
    intake = _intake(db, user_id, start, today)
    exp = expenditure_by_day(conn, start, today, today)
    acts = activities_by_day(conn, start, today)
    weight = current_weight(conn, today)
    target = target_on(db, user_id, today)

    rows, warnings = [], []
    for d in _days(start, today):
        es = intake.get(d, [])
        logged = _logged(es)
        t = _totals(es)
        training = day_training(db, user_id, d, acts.get(d, []))
        meals = {}
        for e in es:
            if e.meal_time != 'supplement' and e.logged_at:
                meals.setdefault(e.meal_time, e.logged_at.strftime('%H:%M'))
        rows.append({
            'date': d.isoformat(), 'logged': logged, 'day_kind': training['kind'],
            'planned': training['planned']['type'] if training['planned'] else None,
            **({n: t[n] for n in NUTRIENTS} if logged else {n: None for n in NUTRIENTS}),
            'protein_per_kg': round(t['protein'] / weight, 2) if logged and weight else None,
            'carbs_per_kg': round(t['carbs'] / weight, 2) if logged and weight else None,
            'estimated_share': t['estimated_share'] if logged else None,
            'meals_logged_at': meals,
            'supplements': sorted({e.food_name for e in es if e.meal_time == 'supplement'}),
            'expenditure_kcal': exp[d]['total'] if d in exp else None,
            'complete_day': d < today,
        })
        floor = REST_DAY_FLOOR if training['kind'] == 'rest' else TRAINING_DAY_FLOOR
        if logged and d < today and t['calories'] < floor:
            warnings.append({'kind': 'low_intake', 'date': d.isoformat(),
                             'message': f"{t['calories']} kcal on a {training['kind']} day "
                                        f"(below {floor:,} kcal)"})

    progress = weight_progress(db, conn, user_id, today, days=28)
    if progress['losing_too_fast']:
        warnings.append({'kind': 'rapid_loss', 'date': today.isoformat(),
                         'message': f"Losing {-progress['rate_kg_per_week']} kg a week, faster than "
                                    f"the {progress['max_loss_kg_per_week']} kg/week cap"})

    logged_rows = [r for r in rows if r['logged'] and r['complete_day']]

    def avg(key, places=0):
        return _r(_mean(r[key] for r in logged_rows), places)

    return {
        'as_of': today.isoformat(),
        'days': rows,
        'logged_days': len(logged_rows),
        'averages': {'calories': avg('calories'), 'protein': avg('protein', 1), 'carbs': avg('carbs', 1),
                     'fat': avg('fat', 1), 'fiber': avg('fiber', 1),
                     'protein_per_kg': avg('protein_per_kg', 2)} if logged_rows else None,
        'weight_kg_7d': weight,
        'target': target_dict(target),
        'warnings': warnings,
        'guardrail': recovery_guardrail(conn, today),
    }


def supplements_for(db, user_id, day, kind):
    """Ingredients with a schedule, as checkboxes: due today, and logged today"""
    from food_library import food_dict, food_item, foods
    logged = {e.food_id for e in entries_between(db, user_id, day, day)
              if e.food_id and e.meal_time == 'supplement'}
    out = []
    for f in foods(db, user_id):
        if not f.schedule:
            continue
        due = f.schedule == 'daily' or kind == 'key'
        dose = food_item(f, 1, f.default_portion)
        out.append({**food_dict(f), 'dose': dose['serving_unit'], 'dose_calories': dose['calories'],
                    'due': due, 'taken': f.id in logged})
    return sorted(out, key=lambda s: (not s['due'], s['name']))


def take_supplement(db, user_id, food_id, day, taken=True):
    """Tick or untick a supplement: log one default portion, or remove it. Commits."""
    from food_library import owned_food
    f = owned_food(db, user_id, food_id)
    if not f:
        raise LookupError('Ingredient not found')
    existing = [e for e in entries_between(db, user_id, day, day)
                if e.food_id == f.id and e.meal_time == 'supplement']
    if taken and not existing:
        add_items(db, user_id, [{'food_id': f.id, 'qty': 1, 'portion': f.default_portion}], day, 'supplement')
    elif not taken:
        for e in existing:
            db.delete(e)
        db.commit()


def day_view(db, conn, user_id, day, today):
    """Everything the Nutrition tab's Today view shows for one day"""
    from food_library import meal_dict, meals
    day = _d(day)
    es = entries_between(db, user_id, day, day)
    acts = activities_by_day(conn, day, day + timedelta(days=1))
    exp = expenditure_by_day(conn, day, day, today)
    training = day_training(db, user_id, day, acts.get(day, []))
    weight = current_weight(conn, today)
    t = _totals(es)
    target = target_on(db, user_id, day)
    return {
        'date': day.isoformat(),
        'is_today': day == today,
        'entries': [entry_dict(e) for e in es],
        'totals': t,
        'protein_per_kg': round(t['protein'] / weight, 2) if weight else None,
        'weight_kg_7d': weight,
        'target': target_dict(target),
        'expenditure': exp.get(day),
        'training': training,
        'tomorrow': day_training(db, user_id, day + timedelta(days=1), acts.get(day + timedelta(days=1), [])),
        'supplements': supplements_for(db, user_id, day, training['kind']),
        'meals': [meal_dict(db, user_id, m) for m in meals(db, user_id)],
        'guardrail': recovery_guardrail(conn, today),
        'rails': rails(db, conn, user_id, today),
    }


def fuelling_check(db, conn, user_id, day, today):
    """Fuelling around one day's session: what's planned, how the day before
    (and the day itself, if under way) was fuelled, and a flag when a deficit
    lands on or before a key session or race"""
    day = _d(day)
    before = day - timedelta(days=1)
    acts = activities_by_day(conn, before, day)
    training = day_training(db, user_id, day, acts.get(day, []))
    weight = current_weight(conn, today)
    target = target_on(db, user_id, day)
    exp = expenditure_by_day(conn, before, day, today)
    intake = _intake(db, user_id, before, day)

    def fuel(d):
        es = intake.get(d, [])
        if not _logged(es):
            return {'date': d.isoformat(), 'logged': False}
        t = _totals(es)
        e = exp.get(d)
        return {'date': d.isoformat(), 'logged': True, 'complete': d < today,
                'calories': t['calories'], 'carbs': t['carbs'], 'protein': t['protein'],
                'carbs_per_kg': round(t['carbs'] / weight, 2) if weight else None,
                'protein_per_kg': round(t['protein'] / weight, 2) if weight else None,
                'expenditure_kcal': e['total'] if e else None,
                'balance_kcal': t['calories'] - e['total'] if e and e['complete'] else None}

    flags = []
    if training['kind'] == 'key':
        deficit = target.deficit_kcal if target and target.deficit_kcal else 0
        prev = fuel(before)
        if prev.get('balance_kcal') is not None and prev['balance_kcal'] < -150:
            flags.append({'kind': 'deficit_before_key_session',
                          'message': f"{-prev['balance_kcal']} kcal short the day before"})
        if deficit > 0:
            flags.append({'kind': 'deficit_target_on_key_day',
                          'message': f"The target is a {_r(deficit)} kcal deficit on a "
                                     f"{'race' if training['race'] else 'key session'} day"})
    return {
        'date': day.isoformat(),
        'session': training,
        'day_before': fuel(before),
        'day': fuel(day) if day <= today else None,
        'weight_kg_7d': weight,
        'target': target_dict(target),
        'flags': flags,
        'guardrail': recovery_guardrail(conn, today),
    }
