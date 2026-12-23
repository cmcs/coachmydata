"""
Weight, body composition and blood pressure over the long term — the latest
readings one by one, then monthly and yearly averages

Read from garmin.db's weight and blood_pressure tables (weigh-ins from a scale
or typed into Garmin Connect, BP entered there; Chris's Withings history was
copied in, see backfill_body_metrics.py). Garmin stores weight, bone and muscle
mass in grams. Its USER_SETTING rows are the weight typed into the Garmin
profile, not a weigh-in, so they're left out. The blood_pressure table keeps
one reading per day.
"""
import sqlite3
from collections import defaultdict


def _kg(grams):
    return round(grams / 1000, 1) if grams else None


def _mean(values, places=1):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), places) if values else None


def _query(conn, sql, params=()):
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []


def _periods(rows, key_len, fields):
    """Average each field over rows grouped by date[:key_len] (7 = month, 4 = year)."""
    groups = defaultdict(list)
    for r in rows:
        groups[r['date'][:key_len]].append(r)
    out = []
    for period in sorted(groups):
        group = groups[period]
        entry = {'period': period, 'readings': len(group)}
        for f in fields:
            entry[f] = _mean([r[f] for r in group])
        out.append(entry)
    return out


# A real weigh-in: not the weight typed into the Garmin profile
WEIGH_IN = "weight > 0 AND COALESCE(source, '') != 'USER_SETTING'"


def daily_weights(conn, start, end):
    """{date: kg} between start and end (ISO dates, inclusive), several
    weigh-ins on one day averaged. The nutrition weight trend reads this."""
    rows = _query(conn, f"""
        SELECT calendar_date, AVG(weight) FROM weight
        WHERE {WEIGH_IN} AND calendar_date BETWEEN ? AND ?
        GROUP BY calendar_date ORDER BY calendar_date
    """, (start, end))
    return {d: round(w / 1000, 2) for d, w in rows}


def weight_history(conn):
    """Every day with a weigh-in, oldest first ({date, kg, body_fat_pct},
    several weigh-ins on one day averaged), and monthly averages
    ({month: 'YYYY-MM', kg, readings}). The Health page's weight chart."""
    days = [{'date': d, 'kg': _kg(w), 'body_fat_pct': round(fat, 1) if fat else None}
            for d, w, fat in _query(conn, f"""
        SELECT calendar_date, AVG(weight), AVG(NULLIF(body_fat, 0)) FROM weight
        WHERE {WEIGH_IN} GROUP BY calendar_date ORDER BY calendar_date
    """)]
    months = [{'month': m['period'], 'kg': m['kg'], 'readings': m['readings']}
              for m in _periods(days, 7, ['kg'])]
    return {'weigh_ins': days, 'monthly': months}


def body_metrics(conn, today, months=24, readings=10):
    """Latest `readings` weigh-ins and BP days (newest first), monthly averages
    over the last `months` months (this one included) and yearly averages over
    everything, oldest first. kg, %, mmHg and bpm; missing values are None.
    """
    weights = [{
        'date': d, 'kg': _kg(w), 'body_fat_pct': fat, 'body_water_pct': water,
        'muscle_kg': _kg(muscle), 'bone_kg': _kg(bone), 'source': source,
    } for d, w, fat, water, muscle, bone, source in _query(conn, f"""
        SELECT calendar_date, weight, body_fat, body_water, muscle_mass, bone_mass, source
        FROM weight
        WHERE {WEIGH_IN}
        ORDER BY timestamp
    """)]
    bps = [{'date': d, 'systolic': s, 'diastolic': di, 'pulse': p}
           for d, s, di, p in _query(conn, """
        SELECT calendar_date, systolic, diastolic, pulse FROM blood_pressure
        WHERE systolic > 0 ORDER BY calendar_date
    """)]

    # The month `months - 1` months before this one
    y, m = divmod(today.year * 12 + today.month - 1 - (months - 1), 12)
    first_month = f'{y:04d}-{m + 1:02d}'

    weight_fields = ['kg', 'body_fat_pct', 'muscle_kg']
    bp_fields = ['systolic', 'diastolic', 'pulse']
    return {
        'as_of': today.isoformat(),
        'weight': {
            'readings': weights[::-1][:readings],
            'monthly': _periods([w for w in weights if w['date'] >= first_month], 7, weight_fields),
            'yearly': _periods(weights, 4, weight_fields),
        },
        'blood_pressure': {
            'readings': bps[::-1][:readings],
            'monthly': _periods([b for b in bps if b['date'] >= first_month], 7, bp_fields),
            'yearly': _periods(bps, 4, bp_fields),
        },
    }
