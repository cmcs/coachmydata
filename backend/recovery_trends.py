"""
Overnight recovery markers over the long term — HRV, overnight heart rate,
resting heart rate and sleep score, night by night and week by week

A night belongs to the morning the athlete woke up (Garmin's calendar_date).
Overnight HR is the average heart rate while asleep: the sleep table's column
only fills on newer syncs, so older nights fall back to the same figure in the
raw sleep JSON. The HRV baseline is Garmin's balanced range (what Garmin
Connect shows as the baseline): the hrv table's baseline_low column is the
lower "low" threshold instead, so the range comes from the raw JSON. The
Health page charts and the coach's recovery_trends tool
both read this, so they can never disagree.

Training load sits alongside, so a change in recovery can be read against
what training did: Garmin's acute load (the last 7 days, weighted), chronic
load (the last 4 weeks) and the optimal range for acute load that Garmin
Connect shades (minTrainingLoadChronic-maxTrainingLoadChronic, in the raw
JSON under the watch's device id). Load is a training-day figure, not a
night's, but it is dated the same way, by Garmin's calendar_date.
"""
import json
import re
import sqlite3
from datetime import datetime, timedelta


def _day(value):
    return datetime.strptime(value[:10], '%Y-%m-%d').date()


def _rows(conn, sql, params):
    """Rows by date; a table this athlete's Garmin data doesn't have is no rows"""
    try:
        return {_day(r[0]): r[1:] for r in conn.execute(sql, params).fetchall()}
    except sqlite3.OperationalError:
        return {}


def _mean(values, places=1):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), places) if values else None


def _num(v):
    return round(v, 1) if v is not None else None


def _load_range(raw):
    """Garmin's optimal acute-load range from training_status raw JSON, or (None, None)"""
    try:
        devices = json.loads(raw or '{}').get('latestTrainingStatusData') or {}
    except ValueError:
        return None, None
    for device in devices.values():
        dto = (device or {}).get('acuteTrainingLoadDTO') or {}
        if dto.get('minTrainingLoadChronic') is not None:
            return dto['minTrainingLoadChronic'], dto.get('maxTrainingLoadChronic')
    return None, None


def _status(phrase):
    """Garmin's status phrase without its feedback number: PRODUCTIVE_3 -> Productive"""
    return re.sub(r'_\d+$', '', phrase).replace('_', ' ').capitalize() if phrase else None


def recovery_trends(conn, today, days=365):
    """Every night of the last `days` (today's included), oldest first, and
    Monday-Sunday weekly averages over the same span.

    Each night has HRV (ms, overnight average) with Garmin's 7-day average and
    baseline range, overnight HR, resting HR, Garmin's sleep score (0-100),
    and 7-day rolling averages of both heart rates and the sleep score. A night with no reading is None, never 0, and a rolling
    average needs 4 of its 7 nights. Each night also has Garmin's acute and
    chronic training load, the optimal range for acute load, and its
    training status (e.g. "Productive").
    """
    start = today - timedelta(days=days - 1)
    # 6 nights before the range, so its first nights have rolling averages too
    lead = start - timedelta(days=6)
    span = (lead.isoformat(), today.isoformat())

    hrv = _rows(conn, """
        SELECT calendar_date, last_night_avg, weekly_avg,
               COALESCE(json_extract(raw_json, '$.baseline.balancedLow'), baseline_low),
               COALESCE(json_extract(raw_json, '$.baseline.balancedUpper'), baseline_upper),
               status
        FROM hrv WHERE calendar_date BETWEEN ? AND ?
    """, span)
    sleep = _rows(conn, """
        SELECT calendar_date,
               COALESCE(average_hr_sleep, json_extract(raw_json, '$.dailySleepDTO.avgHeartRate')),
               sleep_score_overall
        FROM sleep WHERE calendar_date BETWEEN ? AND ?
    """, span)
    resting = _rows(conn, """
        SELECT calendar_date, resting_hr FROM heart_rate WHERE calendar_date BETWEEN ? AND ?
    """, span)

    load = _rows(conn, """
        SELECT calendar_date, acute_load, chronic_load, status, raw_json
        FROM training_status WHERE calendar_date BETWEEN ? AND ?
    """, span)

    nights = []
    for i in range(days + 6):
        d = lead + timedelta(days=i)
        h = hrv.get(d, (None,) * 5)
        nights.append({
            'date': d.isoformat(),
            'hrv': _num(h[0]),
            'hrv_7d': _num(h[1]),
            'hrv_baseline_low': _num(h[2]),
            'hrv_baseline_high': _num(h[3]),
            'hrv_status': h[4],
            'sleep_hr': _num(sleep.get(d, (None, None))[0]),
            'sleep_score': sleep.get(d, (None, None))[1],
            'resting_hr': resting.get(d, (None,))[0],
        })
        acute, chronic, status, raw = load.get(d, (None,) * 4)
        low, high = _load_range(raw)
        nights[-1].update({
            'acute_load': _num(acute),
            'chronic_load': _num(chronic),
            'load_low': _num(low),
            'load_high': _num(high),
            'load_status': _status(status),
        })

    for i, n in enumerate(nights):
        window = nights[max(0, i - 6):i + 1]
        for key in ('sleep_hr', 'resting_hr', 'sleep_score'):
            values = [w[key] for w in window if w[key] is not None]
            n[f'{key}_7d'] = _mean(values) if len(values) >= 4 else None
    nights = nights[6:]

    weeks = []
    week_start = start - timedelta(days=start.weekday())
    while week_start <= today:
        week = [n for n in nights if week_start.isoformat() <= n['date'] < (week_start + timedelta(days=7)).isoformat()]
        weeks.append({
            'start': week_start.isoformat(),
            'hrv': _mean(n['hrv'] for n in week),
            'sleep_hr': _mean(n['sleep_hr'] for n in week),
            'resting_hr': _mean(n['resting_hr'] for n in week),
            'sleep_score': _mean(n['sleep_score'] for n in week),
            'acute_load': _mean([n['acute_load'] for n in week], 0),
            'chronic_load': _mean([n['chronic_load'] for n in week], 0),
            'nights': sum(1 for n in week if n['hrv'] is not None or n['sleep_hr'] is not None),
        })
        week_start += timedelta(days=7)

    return {
        'as_of': today.isoformat(),
        'nights': nights,
        'weeks': weeks,
    }
