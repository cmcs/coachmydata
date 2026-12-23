"""
Running volume over time — by week, by month per year, and year to date

Running only (RUN_SQL: road, trail and treadmill runs); walks, hikes and
rowing never count. Days come from start_time_local, so a run belongs to the
day the athlete ran it. The /api/volume charts and the coach's
run_volume_history tool both read this, so they can never disagree.
"""
from datetime import date, datetime, timedelta

from garmin_router import RUN_SQL


def _day(value):
    return datetime.strptime(value[:10], '%Y-%m-%d').date()


def _same_day_in(year, today):
    """today's month and day in another year; 29 Feb becomes 28 Feb"""
    try:
        return today.replace(year=year)
    except ValueError:
        return date(year, 2, 28)


def run_volume(conn, today, weeks=16, years=3):
    """Running km for the last `weeks` Monday-Sunday weeks (this one included),
    per calendar month for the last `years` years (this one included), and
    year to date on today's date in each year.

    Months before the Garmin data starts, and months still to come, are None
    rather than 0. A year whose data starts after January has no year-to-date
    figure, so a partial first year never looks like a slow one.
    """
    first = conn.execute('SELECT MIN(start_time_local) FROM activity').fetchone()[0]
    data_start = _day(first) if first else today

    week_start = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)
    first_year = today.year - years + 1
    since = min(week_start, date(first_year, 1, 1))

    rows = conn.execute(f"""
        SELECT date(start_time_local), SUM(distance_meters), COUNT(*)
        FROM activity
        WHERE {RUN_SQL} AND date(start_time_local) BETWEEN ? AND ?
        GROUP BY 1
    """, (since.isoformat(), today.isoformat())).fetchall()
    by_day = {_day(d): ((m or 0) / 1000, n) for d, m, n in rows}

    week_list = []
    for i in range(weeks):
        start = week_start + timedelta(weeks=i)
        days = [by_day.get(start + timedelta(days=d), (0, 0)) for d in range(7)]
        week_list.append({
            'start': start.isoformat(),
            'km': round(sum(km for km, _ in days), 1),
            'runs': sum(n for _, n in days),
        })

    months = {}
    for year in range(first_year, today.year + 1):
        totals = [0.0] * 12
        for d, (km, _) in by_day.items():
            if d.year == year:
                totals[d.month - 1] += km
        months[str(year)] = [
            None if (year, m) < (data_start.year, data_start.month) or (year, m) > (today.year, today.month)
            else round(totals[m - 1], 1)
            for m in range(1, 13)
        ]

    ytd = {}
    for year in range(first_year, today.year + 1):
        if data_start > date(year, 1, 31) and year != today.year:
            continue
        end = _same_day_in(year, today)
        ytd[str(year)] = round(sum(km for d, (km, _) in by_day.items()
                                   if date(year, 1, 1) <= d <= end), 1)

    return {
        'as_of': today.isoformat(),
        'data_start': data_start.isoformat(),
        'weeks': week_list,
        'months': months,
        'ytd': ytd,
    }


# The This Week's Plan card counts Garmin's Run and Treadmill types only
WEEK_CARD_TYPES = ('running', 'treadmill_running')


def week_run_km(conn, today):
    """km of Run and Treadmill activities from this Monday to today, planned
    or not, by local start time"""
    monday = today - timedelta(days=today.weekday())
    km = conn.execute(f"""
        SELECT SUM(distance_meters) FROM activity
        WHERE activity_type IN ({','.join('?' * len(WEEK_CARD_TYPES))})
          AND date(start_time_local) BETWEEN ? AND ?
    """, (*WEEK_CARD_TYPES, monday.isoformat(), today.isoformat())).fetchone()[0]
    return round((km or 0) / 1000, 1)


def prev_four_week_run_km(conn, today):
    """Average running km over the four Monday-Sunday weeks before this one,
    the same figure as the Volume card's "prev 4-week avg" """
    weeks = run_volume(conn, today, weeks=5, years=1)['weeks'][:4]
    return round(sum(w['km'] for w in weeks) / len(weeks), 1) if weeks else None


def _for_user(email, fn, what):
    """fn(conn) on a user's Garmin DB, read-only; None if there's no DB or it can't be read"""
    import sqlite3
    from paths import garmin_db_for
    try:
        path = garmin_db_for(email)
        if not path.exists():
            return None
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            return fn(conn)
        finally:
            conn.close()
    except Exception as e:
        print(f"[run_volume] skipped {what}: {e}")
        return None


def week_run_km_for_user(email, today):
    """week_run_km for a user's Garmin DB; None if there's no DB or it can't be read"""
    return _for_user(email, lambda conn: week_run_km(conn, today), "this week's km")


def prev_four_week_run_km_for_user(email, today):
    """prev_four_week_run_km for a user's Garmin DB; None if it can't be read"""
    return _for_user(email, lambda conn: prev_four_week_run_km(conn, today), 'the 4-week average')
