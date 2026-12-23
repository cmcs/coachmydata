"""
Rowing volume over time — by week, by month per year, and year to date

Rowing volume is time, not distance: erg sessions come from a watch that isn't
paired to the erg, so their distance is missing or a guess. Time is session
time (duration_seconds, rests included) for erg and water alike, the same as
garmin_week_summary's row_minutes and the dashboard's last-7-days card. Only
on-water km is measured, so it's reported alongside, never as the volume. The
/api/volume?sport=rowing charts and the coach's row_volume_history tool both
read this, so they can never disagree.
"""
from datetime import date, timedelta

from rowing import ERG_SQL, WATER_SQL, ROW_SQL
from run_volume import _day, _same_day_in


def row_volume(conn, today, weeks=16, years=3):
    """Rowing hours (erg and water separately) and on-water km for the last
    `weeks` Monday-Sunday weeks (this one included), hours per calendar month
    for the last `years` years (this one included), and year to date on
    today's date in each year.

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
        SELECT date(start_time_local),
               SUM(CASE WHEN {ERG_SQL} THEN duration_seconds ELSE 0 END),
               SUM(CASE WHEN {WATER_SQL} THEN duration_seconds ELSE 0 END),
               SUM(CASE WHEN {WATER_SQL} THEN distance_meters ELSE 0 END),
               COUNT(*)
        FROM activity
        WHERE {ROW_SQL} AND date(start_time_local) BETWEEN ? AND ?
        GROUP BY 1
    """, (since.isoformat(), today.isoformat())).fetchall()
    # day -> (erg hours, water hours, water km, sessions)
    by_day = {_day(d): ((erg or 0) / 3600, (water or 0) / 3600, (m or 0) / 1000, n)
              for d, erg, water, m, n in rows}
    empty = (0, 0, 0, 0)

    week_list = []
    for i in range(weeks):
        start = week_start + timedelta(weeks=i)
        days = [by_day.get(start + timedelta(days=d), empty) for d in range(7)]
        erg = sum(d[0] for d in days)
        water = sum(d[1] for d in days)
        week_list.append({
            'start': start.isoformat(),
            'hours': round(erg + water, 2),
            'erg_hours': round(erg, 2),
            'water_hours': round(water, 2),
            'water_km': round(sum(d[2] for d in days), 1),
            'sessions': sum(d[3] for d in days),
        })

    months = {}
    for year in range(first_year, today.year + 1):
        totals = [0.0] * 12
        for d, (erg, water, _, _) in by_day.items():
            if d.year == year:
                totals[d.month - 1] += erg + water
        months[str(year)] = [
            None if (year, m) < (data_start.year, data_start.month) or (year, m) > (today.year, today.month)
            else round(totals[m - 1], 1)
            for m in range(1, 13)
        ]

    ytd, ytd_water_km = {}, {}
    for year in range(first_year, today.year + 1):
        if data_start > date(year, 1, 31) and year != today.year:
            continue
        end = _same_day_in(year, today)
        days = [v for d, v in by_day.items() if date(year, 1, 1) <= d <= end]
        ytd[str(year)] = round(sum(erg + water for erg, water, _, _ in days), 1)
        ytd_water_km[str(year)] = round(sum(km for _, _, km, _ in days), 1)

    return {
        'as_of': today.isoformat(),
        'data_start': data_start.isoformat(),
        'weeks': week_list,
        'months': months,
        'ytd': ytd,
        'ytd_water_km': ytd_water_km,
    }
