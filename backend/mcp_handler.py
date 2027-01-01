"""
MCP tool handler - executes MCP tools against user's Garmin database
"""
import os
import sqlite3
import json
from pathlib import Path
from garmin_router import GarminRouter
from paths import garmin_db_for
from garmin_router import WALK_HIKE_SQL, RUN_SQL
import rowing
import strength
import run_volume
import row_volume
import recovery_trends
import body_metrics
from terrain_elevation import elevation_for


def recent_load(conn, days=10, today=None, user_id=None):
    """Every activity and each morning's recovery markers for the last `days` days.

    Running-only summaries hide the rest of what the legs did: a long walk or
    hike scores as low training effect because the HR stays low, yet the
    distance on foot is what the next day's legs feel. This reports that
    distance plainly and leaves the judgement to the coach.
    """
    from datetime import date, datetime, timedelta

    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 10
    days = max(1, min(days, 21))
    today = today or date.today()
    start = today - timedelta(days=days - 1)
    cursor = conn.cursor()

    by_day = {}
    for i in range(days):
        d = str(start + timedelta(days=i))
        by_day[d] = {'date': d, 'weekday': (start + timedelta(days=i)).strftime('%a'),
                     'run_km': 0.0, 'walk_hike_km': 0.0, 'row_minutes': 0, 'row_km': 0.0,
                     'activities': []}

    # Rowing has its own measures (split, stroke rate) that live on the laps.
    # Like the recovery markers below, missing detail never fails the call.
    try:
        rows_by_id = {s['activity_id']: s for s in rowing.fetch_sessions(
            conn, 'DATE(start_time_local) BETWEEN ? AND ?', (str(start), str(today)))}
    except sqlite3.Error:
        rows_by_id = {}

    cursor.execute(f"""
        SELECT activity_id, DATE(start_time_local), activity_type, activity_name,
               distance_meters, duration_seconds,
               average_hr, {RUN_SQL} AS is_run, {WALK_HIKE_SQL} AS is_walk_hike
        FROM activity
        WHERE DATE(start_time_local) BETWEEN ? AND ?
        ORDER BY start_time_local
    """, (str(start), str(today)))
    rows = cursor.fetchall()
    # Climb from the terrain under the route, never the watch's barometric
    # figure; activities without one (no GPS track) carry no elevation
    terrain = elevation_for(user_id, [r[0] for r in rows]) if user_id else {}
    for (activity_id, d, atype, name, dist_m, dur_s, hr,
         is_run, is_walk_hike) in rows:
        day = by_day.get(d)
        if day is None:
            continue
        km = round((dist_m or 0) / 1000.0, 1)
        if is_run:
            day['run_km'] = round(day['run_km'] + km, 1)
        elif is_walk_hike:
            day['walk_hike_km'] = round(day['walk_hike_km'] + km, 1)
        row = rows_by_id.get(activity_id)
        if row:
            day['row_minutes'] = round(day['row_minutes'] + row['minutes'])
            if row['km'] and not row['distance_estimated']:
                day['row_km'] = round(day['row_km'] + row['km'], 1)
        elev = terrain.get(activity_id)
        day['activities'].append({
            'type': atype,
            'name': name,
            'km': km,
            'duration_min': round((dur_s or 0) / 60),
            **({'elevation_gain_m': round(elev['gain_m']), 'elevation_loss_m': round(elev['loss_m'])}
               if elev else {}),
            'avg_hr': round(hr) if hr else None,
            **({'row': {k: row[k] for k in ('kind', 'split', 'spm', 'max_spm', 'distance_estimated')}}
               if row else {}),
        })

    # Morning recovery markers. Each table may be missing on older databases,
    # and a missing marker is simply absent — never a reason to fail the call.
    markers = [
        ('readiness', "SELECT calendar_date, score, level FROM training_readiness",
         lambda r: {'score': r[1], 'level': r[2]}),
        ('hrv', "SELECT calendar_date, last_night_avg, status FROM hrv",
         lambda r: {'last_night_avg': r[1], 'status': r[2]}),
        ('body_battery_at_wake', "SELECT calendar_date, at_wake FROM body_battery",
         lambda r: r[1]),
        ('sleep', "SELECT calendar_date, sleep_score_overall, resting_heart_rate FROM sleep",
         lambda r: {'score': r[1], 'resting_hr': r[2]}),
    ]
    for key, sql, shape in markers:
        try:
            cursor.execute(sql + " WHERE calendar_date BETWEEN ? AND ?", (str(start), str(today)))
        except sqlite3.Error:
            continue
        for r in cursor.fetchall():
            day = by_day.get(str(r[0])[:10])
            if day is not None:
                day[key] = shape(r)

    return {
        'days': list(by_day.values()),
        'note': ('run_km and walk_hike_km are distance on foot. Walking/hiking is not running '
                 'volume but loads the legs: judge it by distance, not by Garmin training effect '
                 'or HR, which read a long easy walk as "recovery". row_minutes covers erg and '
                 'water rowing; row_km counts only measured (water/GPS) distance — erg distance '
                 'from an unpaired watch is an estimate, so judge erg work by time, HR and '
                 'stroke rate (row.spm).'),
    }


def rowing_sessions(conn, params):
    """Recent rowing sessions, or one session's laps (500 m splits on the water)"""
    activity_id = params.get('activity_id')
    if activity_id:
        sessions = rowing.fetch_sessions(conn, 'activity_id = ?', (int(activity_id),))
        if not sessions:
            return {'error': f'No rowing activity {activity_id}'}
        session = sessions[0]
        laps = rowing.laps_by_activity(conn, {session['activity_id']: session['kind']})
        return {**session, 'laps': laps.get(session['activity_id'], [])}

    try:
        days = max(1, min(int(params.get('days', 30)), 365))
    except (TypeError, ValueError):
        days = 30
    where, args = "DATE(start_time_local) >= DATE('now', 'localtime', ?)", [f'-{days - 1} days']
    kind = params.get('kind')
    if kind == 'erg':
        where += f' AND {rowing.ERG_SQL}'
    elif kind == 'water':
        where += f' AND {rowing.WATER_SQL}'
    return {
        'sessions': rowing.fetch_sessions(conn, where, tuple(args)),
        'note': ('split is time per 500 m (water: moving time, rests excluded). spm is strokes '
                 'per minute. Erg sessions come from a watch not paired to the erg: km there, '
                 'when present, is an estimate (distance_estimated) and usually missing, so do '
                 'not derive or guess erg splits — judge erg work by time, HR and stroke rate. '
                 'Pass activity_id for per-lap detail.'),
    }


# garmin_query results go into the chat transcript and are resent every turn
# after: one SELECT * on a raw_json column once cost ~150k tokens a reply
QUERY_MAX_ROWS = 200
QUERY_MAX_CELL = 2000


def _query_result(columns, rows):
    """Rows as dicts, with long cells replaced by a note and at most
    QUERY_MAX_ROWS rows"""
    def cell(v):
        if isinstance(v, (bytes, str)) and len(v) > QUERY_MAX_CELL:
            return (f'<{len(v)} chars omitted: select the fields you need, '
                    f"e.g. json_extract(raw_json, '$.field')>")
        return v
    result = {'columns': columns,
              'rows': [dict(zip(columns, map(cell, row))) for row in rows[:QUERY_MAX_ROWS]],
              'count': min(len(rows), QUERY_MAX_ROWS)}
    if len(rows) > QUERY_MAX_ROWS:
        result['truncated'] = f'Only the first {QUERY_MAX_ROWS} rows: aggregate or add a LIMIT'
    return result


def garmin_schema(conn, tables=''):
    """What garmin_query can read: every table with its row count, or the
    columns of the tables asked for (comma-separated)"""
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    wanted = [t.strip() for t in (tables or '').split(',') if t.strip()]
    if not wanted:
        counts = {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
        return {'tables': {n: c for n, c in counts.items() if c},
                'empty_tables': [n for n, c in counts.items() if not c],
                'note': 'Row counts. Pass tables="sleep,stress" for the columns of those tables.'}
    unknown = [t for t in wanted if t not in names]
    if unknown:
        return {'error': f"No such table: {', '.join(unknown)}", 'available': names}
    return {'tables': {n: [r[1] for r in conn.execute(f'PRAGMA table_info("{n}")')] for n in wanted}}


def garmin_physiology(conn):
    """Garmin's own lactate threshold HR and HR zones, per sport; {} if it has
    none. Threshold pace is left out: garmin.db stores a speed in an
    unconfirmed unit, and often none."""
    result = {}
    try:
        for key, column in (('running', 'heart_rate'), ('cycling', 'heart_rate_cycling'),
                            ('rowing', 'heart_rate_rowing')):
            row = conn.execute(f"""
                SELECT calendar_date, {column} FROM lactate_threshold
                WHERE {column} > 0 ORDER BY calendar_date DESC LIMIT 1""").fetchone()
            if row:
                result.setdefault('lactate_threshold_hr', {})[key] = {
                    'bpm': row[1], 'as_of': str(row[0])[:10]}
    except sqlite3.Error:
        pass  # older garmin.db without the table
    try:
        for (raw,) in conn.execute('SELECT raw_json FROM hr_zones ORDER BY id'):
            try:
                z = json.loads(raw)
            except (TypeError, ValueError):
                continue
            floors = [z.get(f'zone{i}Floor') for i in range(1, 6)]
            if all(isinstance(f, (int, float)) and f > 0 for f in floors):
                result.setdefault('hr_zones', {})[(z.get('sport') or 'DEFAULT').lower()] = {
                    'zone_floors_bpm': floors,  # zones 1-5; later rows win
                    'max_hr': z.get('maxHeartRateUsed'),
                    'method': z.get('trainingMethod')}
    except sqlite3.Error:
        pass
    return result


def _race_time(secs):
    if not secs:
        return None
    s = int(secs)
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def race_predictions(conn, weeks=26):
    """Garmin's latest predicted times, and the last prediction of each of the
    `weeks` Monday-Sunday weeks up to it"""
    row = conn.execute("""
        SELECT calendar_date, time_5k, time_10k, time_half_marathon, time_marathon
        FROM race_predictions ORDER BY calendar_date DESC LIMIT 1""").fetchone()
    if not row:
        return {'error': 'No race predictions available'}
    # 'weekday 0' is the Sunday ending the week; SQLite takes the other columns
    # from the row holding MAX(calendar_date)
    history = conn.execute("""
        SELECT MAX(calendar_date), time_5k, time_10k, time_half_marathon, time_marathon
        FROM race_predictions
        WHERE DATE(calendar_date, 'weekday 0') > DATE(?, 'weekday 0', ?)
        GROUP BY DATE(calendar_date, 'weekday 0')
        ORDER BY 1""", (row[0], f'-{weeks * 7} days')).fetchall()
    return {
        'as_of': row[0],
        'predictions': {name: {'time': _race_time(secs), 'seconds': secs}
                        for name, secs in zip(('5K', '10K', 'Half Marathon', 'Marathon'), row[1:])},
        'history': [{'date': r[0], '5K': _race_time(r[1]), '10K': _race_time(r[2]),
                     'Half Marathon': _race_time(r[3]), 'Marathon': _race_time(r[4])}
                    for r in history],
    }


def _deny_attach(action, *_):
    """sqlite3 authorizer for garmin_query: no ATTACH or DETACH"""
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


class MCPHandler:
    """Handles MCP tool execution"""

    def __init__(self, user, user_settings):
        self.user = user
        self.user_settings = user_settings
        self.db_path = garmin_db_for(user.email)
        self.router = GarminRouter(user, user_settings)

    def execute_tool(self, tool_name, tool_input):
        """Execute an MCP tool"""

        if tool_name == 'athlete_profile':
            return self._get_athlete_profile()

        # Get database connection
        conn = sqlite3.connect(str(self.db_path))

        try:
            # Route to appropriate MCP tool handler
            if tool_name == 'garmin_query':
                # Direct SQL query
                sql = tool_input.get('sql', '')
                # Read-only: the coach's SQL can't change Garmin data, and it
                # can't ATTACH another file (another athlete's garmin.db, app.db)
                conn.execute('PRAGMA query_only = ON')
                conn.set_authorizer(_deny_attach)
                cursor = conn.cursor()
                cursor.execute(sql)

                # Fetch results
                rows = cursor.fetchmany(QUERY_MAX_ROWS + 1)
                columns = [desc[0] for desc in cursor.description] if cursor.description else []
                return _query_result(columns, rows)

            elif tool_name == 'garmin_schema':
                return garmin_schema(conn, tool_input.get('tables', ''))

            elif tool_name == 'garmin_activities':
                # Get activities with filters
                limit = tool_input.get('limit', 20)
                activity_type = tool_input.get('activity_type')

                query = """
                    SELECT activity_id, activity_name, activity_type,
                           start_time_local, distance_meters, duration_seconds,
                           average_hr
                    FROM activity
                    WHERE 1=1
                """
                params = []

                if activity_type:
                    query += " AND activity_type = ?"
                    params.append(activity_type)

                query += " ORDER BY start_time_local DESC LIMIT ?"
                params.append(limit)

                cursor = conn.cursor()
                cursor.execute(query, params)

                rows = cursor.fetchall()
                columns = [desc[0] for desc in cursor.description]

                activities = [dict(zip(columns, row)) for row in rows]
                # Terrain climb under the route, never the watch's barometric
                # figure; no GPS track = no elevation_gain key
                terrain = elevation_for(self.user.id, [a['activity_id'] for a in activities])
                for a in activities:
                    elev = terrain.get(a['activity_id'])
                    if elev:
                        a['elevation_gain'] = round(elev['gain_m'])
                return {'activities': activities}

            elif tool_name == 'garmin_activity_splits':
                activity_id = tool_input.get('activity_id')
                cursor = conn.cursor()

                # Activity summary
                cursor.execute("""
                    SELECT activity_id, activity_name, activity_type,
                           start_time_local,
                           ROUND(distance_meters/1000.0, 2) as distance_km,
                           duration_seconds,
                           average_hr, max_hr, average_speed,
                           avg_cadence, aerobic_training_effect, anaerobic_training_effect
                    FROM activity WHERE activity_id = ?
                """, (activity_id,))
                row = cursor.fetchone()
                if not row:
                    return {'error': f'Activity {activity_id} not found'}

                cols = [d[0] for d in cursor.description]
                summary = dict(zip(cols, row))

                # Convert speed to pace
                spd = summary.pop('average_speed', None)
                if spd and spd > 0:
                    secs = 1000.0 / spd
                    summary['avg_pace'] = f"{int(secs//60)}:{int(secs%60):02d}/km"

                # Per-lap splits
                cursor.execute("""
                    SELECT split_number,
                           ROUND(distance_meters) as dist_m,
                           duration_seconds,
                           average_hr, max_hr, avg_cadence,
                           average_speed, normalized_power
                    FROM activity_splits
                    WHERE activity_id = ?
                    ORDER BY split_number
                """, (activity_id,))
                split_rows = cursor.fetchall()
                split_cols = [d[0] for d in cursor.description]
                splits = []
                for sr in split_rows:
                    s = dict(zip(split_cols, sr))
                    spd = s.pop('average_speed', None)
                    if spd and spd > 0:
                        sec = 1000.0 / spd
                        s['pace'] = f"{int(sec//60)}:{int(sec%60):02d}/km"
                    splits.append(s)

                # Running dynamics if available
                cursor.execute("""
                    SELECT avg_gct, avg_gct_balance, avg_vert_osc,
                           avg_vert_ratio, avg_stride_len
                    FROM running_dynamics WHERE activity_id = ?
                """, (activity_id,))
                dyn_row = cursor.fetchone()
                dynamics = None
                if dyn_row:
                    dyn_cols = [d[0] for d in cursor.description]
                    dynamics = dict(zip(dyn_cols, dyn_row))

                return {
                    'summary': summary,
                    'splits': splits,
                    'dynamics': dynamics,
                    'note': (
                        'splits contains per-lap data. '
                        'For interval workouts, identify WORK laps by pace near the target and easy laps by slower pace. '
                        'Judge interval quality by the work laps, not the overall avg_pace which includes warmup/cooldown.'
                    )
                }

            elif tool_name == 'garmin_records':
                # Get personal records
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT pr_type, display_name, value, activity_id, pr_date
                    FROM personal_record
                    WHERE activity_id > 0
                    ORDER BY pr_type
                """)

                rows = cursor.fetchall()
                columns = [desc[0] for desc in cursor.description]

                return {
                    'records': [dict(zip(columns, row)) for row in rows]
                }

            elif tool_name == 'garmin_health_summary':
                # Get health summary for date range
                start_date = tool_input.get('start_date')
                end_date = tool_input.get('end_date', start_date)

                cursor = conn.cursor()

                # Get steps
                cursor.execute("""
                    SELECT calendar_date, total_steps, distance_meters
                    FROM steps
                    WHERE calendar_date BETWEEN ? AND ?
                    ORDER BY calendar_date
                """, (start_date, end_date))

                steps_rows = cursor.fetchall()

                # Get sleep
                cursor.execute("""
                    SELECT calendar_date, sleep_time_seconds, deep_sleep_seconds,
                           light_sleep_seconds, rem_sleep_seconds
                    FROM sleep
                    WHERE calendar_date BETWEEN ? AND ?
                    ORDER BY calendar_date
                """, (start_date, end_date))

                sleep_rows = cursor.fetchall()

                # Get heart rate
                cursor.execute("""
                    SELECT calendar_date, resting_hr, min_hr, max_hr
                    FROM heart_rate
                    WHERE calendar_date BETWEEN ? AND ?
                    ORDER BY calendar_date
                """, (start_date, end_date))

                hr_rows = cursor.fetchall()

                return {
                    'steps': [{'date': r[0], 'steps': r[1], 'distance_m': r[2]} for r in steps_rows],
                    'sleep': [{'date': r[0], 'total_sec': r[1], 'deep_sec': r[2], 'light_sec': r[3], 'rem_sec': r[4]} for r in sleep_rows],
                    'heart_rate': [{'date': r[0], 'resting': r[1], 'min': r[2], 'max': r[3]} for r in hr_rows]
                }

            elif tool_name == 'garmin_today':
                # Today's summary
                from datetime import datetime
                today = datetime.now().strftime('%Y-%m-%d')

                cursor = conn.cursor()

                # Today's activity
                cursor.execute("""
                    SELECT COUNT(*), SUM(distance_meters), SUM(duration_seconds)
                    FROM activity
                    WHERE DATE(start_time_local) = ?
                """, (today,))

                activity_row = cursor.fetchone()

                # Today's health
                cursor.execute("SELECT total_steps FROM steps WHERE calendar_date = ?", (today,))
                steps_row = cursor.fetchone()

                cursor.execute("SELECT resting_hr FROM heart_rate WHERE calendar_date = ?", (today,))
                hr_row = cursor.fetchone()

                return {
                    'date': today,
                    'activities_count': activity_row[0] if activity_row else 0,
                    'total_distance_m': activity_row[1] if activity_row and activity_row[1] else 0,
                    'total_duration_sec': activity_row[2] if activity_row and activity_row[2] else 0,
                    'steps': steps_row[0] if steps_row else 0,
                    'resting_hr': hr_row[0] if hr_row else None
                }

            elif tool_name == 'garmin_race_predictions':
                try:
                    weeks = max(1, min(int(tool_input.get('weeks', 26)), 104))
                except (TypeError, ValueError):
                    weeks = 26
                return race_predictions(conn, weeks)

            elif tool_name == 'garmin_week_summary':
                # Weekly summary (RUNNING ONLY, Monday-Sunday weeks)
                weeks_ago = tool_input.get('weeks_ago', 0)
                num_weeks = tool_input.get('num_weeks', 1)

                weeks = []
                for i in range(weeks_ago, weeks_ago + num_weeks):
                    summary = self.router.get_weekly_summary_offset(weeks_ago=i)
                    weeks.append({
                        'week_offset': i,
                        'week_start': summary['week_start'][:10],
                        'week_end': summary['week_end'][:10],
                        'activities': summary['activities'],
                        'distance_km': summary['distance_km'],
                        'duration': summary['duration'],
                        'elevation_gain': summary['elevation_gain'],
                        'walk_hike_count': summary['walk_hike_count'],
                        'walk_hike_km': summary['walk_hike_km'],
                        'row_sessions': summary['row_sessions'],
                        'erg_sessions': summary['erg_sessions'],
                        'water_sessions': summary['water_sessions'],
                        'row_minutes': summary['row_minutes'],
                        'water_row_km': summary['water_row_km'],
                    })

                return {
                    'weeks': weeks,
                    'note': ('Weeks run Monday-Sunday. activities/distance_km/duration/elevation_gain '
                             'are running only; elevation_gain is the terrain climb under the GPS '
                             'runs that have one (null when none do). walk_hike_km is walking and hiking distance — not '
                             'running volume, but real load on the legs. row_* covers rowing: '
                             'row_minutes is erg + water time; water_row_km is measured on-water '
                             'distance (erg distance is not measured). Use rowing_sessions for '
                             'splits and stroke rates.')
                }

            elif tool_name == 'recent_load':
                return recent_load(conn, tool_input.get('days', 10), user_id=self.user.id)

            elif tool_name == 'rowing_sessions':
                return rowing_sessions(conn, tool_input)

            elif tool_name == 'strength_history':
                try:
                    days = max(7, min(int(tool_input.get('days', 90)), 365))
                except (TypeError, ValueError):
                    days = 90
                return strength.strength_history(conn, days=days, user_id=self.user.id)

            elif tool_name == 'log_strength':
                import strength_log
                return strength_log.log(self.user.id, tool_input)

            elif tool_name == 'delete_strength_log':
                import strength_log
                return strength_log.delete(self.user.id, tool_input)

            elif tool_name == 'optional_session_history':
                import optional_session
                from database import SessionLocal
                try:
                    days = max(7, min(int(tool_input.get('days', 28)), 180))
                except (TypeError, ValueError):
                    days = 28
                db = SessionLocal()
                try:
                    return optional_session.history(db, conn, self.user.id, days=days)
                finally:
                    db.close()

            elif tool_name == 'run_volume_history':
                try:
                    weeks = max(1, min(int(tool_input.get('weeks', 16)), 104))
                    years = max(1, min(int(tool_input.get('years', 3)), 10))
                except (TypeError, ValueError):
                    weeks, years = 16, 3
                from datetime import date
                return run_volume.run_volume(conn, date.today(), weeks=weeks, years=years)

            elif tool_name == 'row_volume_history':
                try:
                    weeks = max(1, min(int(tool_input.get('weeks', 16)), 104))
                    years = max(1, min(int(tool_input.get('years', 3)), 10))
                except (TypeError, ValueError):
                    weeks, years = 16, 3
                from datetime import date
                return row_volume.row_volume(conn, date.today(), weeks=weeks, years=years)

            elif tool_name == 'recovery_trends':
                try:
                    weeks = max(1, min(int(tool_input.get('weeks', 26)), 104))
                    nights = max(0, min(int(tool_input.get('nights', 14)), 60))
                except (TypeError, ValueError):
                    weeks, nights = 26, 14
                from datetime import date
                data = recovery_trends.recovery_trends(conn, date.today(), days=max(weeks * 7, nights))
                return {'as_of': data['as_of'],
                        'weeks': data['weeks'][-weeks:],
                        'nights': data['nights'][len(data['nights']) - nights:]}

            elif tool_name == 'body_metrics':
                try:
                    months = max(1, min(int(tool_input.get('months', 24)), 180))
                    readings = max(0, min(int(tool_input.get('readings', 10)), 50))
                except (TypeError, ValueError):
                    months, readings = 24, 10
                from datetime import date
                return body_metrics.body_metrics(conn, date.today(), months=months, readings=readings)

            elif tool_name == 'garmin_activity_trackpoints':
                # Get minute-by-minute trackpoint data for detailed analysis
                activity_id = tool_input.get('activity_id')
                start_minute = tool_input.get('start_minute', 0)
                limit = tool_input.get('limit', 1000)

                from activity_extractor import extract_activity_data

                # Get the extracted activity data which includes trackpoints
                activity_data = extract_activity_data(self.user.email, int(activity_id), self.user.id)

                trackpoints = activity_data.get('trackpoints_sampled', [])

                # Slice based on start_minute and limit
                if start_minute > 0:
                    trackpoints = trackpoints[start_minute:]

                if limit:
                    trackpoints = trackpoints[:limit]

                return {
                    'activity_id': activity_id,
                    'total_trackpoints': len(activity_data.get('trackpoints_sampled', [])),
                    'returned_trackpoints': len(trackpoints),
                    'trackpoints': trackpoints,
                    'note': 'Trackpoints are at 1-minute intervals. Each point includes elapsed_min, distance_km, pace (MM:SS/km), hr (bpm), and cadence (spm).'
                }

            elif tool_name == 'activity_coaching_report':
                # Generate coaching analysis for activity
                activity_id = tool_input.get('activity_id')
                focus = tool_input.get('focus', 'all')

                from datetime import date
                from activity_extractor import extract_activity_data, get_coaching_context, planned_around
                from coaching_analysis_prompt import build_coaching_prompt, build_strength_prompt
                from llm_client import get_llm_client

                # Extract activity data
                activity_data = extract_activity_data(self.user.email, int(activity_id), self.user.id)

                # Get coaching context
                activity_date = activity_data['summary']['date']
                coaching_context = get_coaching_context(self.user.id, int(activity_id), activity_date)

                # Rowing gets its own measures (split, stroke rate) and coach
                rowing_session = None
                if rowing.row_kind(activity_data['summary']['type']):
                    detail = rowing_sessions(conn, {'activity_id': activity_id})
                    rowing_session = None if 'error' in detail else detail

                # Strength is judged by its sets, not by running's measures
                strength_session = strength.activity_session(conn, activity_id, user_id=self.user.id)

                # Hourly weather and the wind along the route (already
                # fetched by sync or by opening the activity; fetched now if not)
                conditions = None
                try:
                    from activity_detail import activity_detail
                    view = None if strength_session else activity_detail(self.db_path, activity_id, self.user.id)
                    if view and view['weather']:
                        # Fetched just now if it wasn't there for extract_activity_data
                        activity_data['weather'] = view['weather']
                        if view['weather'].get('hours'):
                            conditions = view
                except Exception as e:
                    print(f"[activity_coaching_report] no weather for {activity_id}: {e}")

                # Build coaching prompt
                coach = 'rowing' if rowing_session else 'running'
                if strength_session:
                    from database import SessionLocal
                    from models import primary_sport_for
                    with SessionLocal() as db:
                        sport = primary_sport_for(db, self.user.id)
                    coach = f'{sport} and strength'
                    activity_data['weather'] = None
                    prompt = build_strength_prompt(
                        activity_data, coaching_context, strength_session,
                        planned_around(self.user.id, date.fromisoformat(activity_date)), sport)
                else:
                    prompt = build_coaching_prompt(activity_data, coaching_context, focus, rowing_session,
                                                   conditions=conditions)

                # Call LLM to generate coaching analysis. On the Claude API it's
                # ACTIVITY_REPORT_MODEL, else the chat's Standard model (Sonnet):
                # Opus is more than a one-activity report needs
                llm = get_llm_client()
                model_id = None
                if hasattr(llm, 'chat_modes'):
                    model_id = os.getenv('ACTIVITY_REPORT_MODEL') or llm.chat_modes['standard']
                import ai_usage
                with ai_usage.tagged(ai_usage.ACTIVITY_REPORT, self.user.id, ref_id=str(activity_id)):
                    response = llm.converse_with_tool_handler(
                        messages=[{'role': 'user', 'content': [{'text': prompt}]}],
                        tools=[],
                        tool_handler=lambda n, i: {},
                        system_prompt=f"You are an elite {coach} coach analyzing performance data.",
                        max_iterations=1,
                        max_tokens=2048,
                        model_id=model_id
                    )

                # Extract JSON from response
                content = ''
                for block in response.get('content', []):
                    if 'text' in block:
                        content += block['text']

                # Parse JSON response
                try:
                    report = json.loads(content.strip())
                except json.JSONDecodeError:
                    # If parsing fails, return the raw text
                    return {'error': 'Failed to parse coaching analysis response'}

                report['extracted_data_path'] = f"data/garmin/{self.user.email}/analysis/{activity_id}.json"
                # The report page credits Open-Meteo (CC BY 4.0) when its weather was used
                report['weather_source'] = 'Open-Meteo' if activity_data.get('weather') else None
                report['model'] = model_id or getattr(llm, 'model_id', None)
                return report

            elif tool_name == 'star_activity':
                activity_id = tool_input.get('activity_id')
                starred = tool_input.get('starred', True)

                if starred:
                    return self.router.star_activity(activity_id)
                else:
                    return self.router.unstar_activity(activity_id)

            else:
                # Unknown tool
                return {'error': f'Unknown tool: {tool_name}'}

        finally:
            conn.close()

    def _get_athlete_profile(self):
        """Get athlete profile from app database"""
        from models import AthleteProfile
        from database import SessionLocal
        from datetime import datetime

        db = SessionLocal()
        try:
            profile = db.query(AthleteProfile).filter(
                AthleteProfile.user_id == self.user.id
            ).first()

            if not profile:
                return {'error': 'No athlete profile configured', **self._garmin_physiology()}

            result = {}
            if profile.date_of_birth:
                result['date_of_birth'] = profile.date_of_birth
                try:
                    dob = datetime.strptime(profile.date_of_birth, '%Y-%m-%d')
                    result['age'] = (datetime.now() - dob).days // 365
                except ValueError:
                    pass

            if profile.gender: result['gender'] = profile.gender
            if profile.weight_kg: result['weight_kg'] = profile.weight_kg
            if profile.height_cm: result['height_cm'] = profile.height_cm
            result['primary_sport'] = profile.primary_sport or 'running'
            if profile.resting_hr: result['resting_hr'] = profile.resting_hr
            if profile.max_hr: result['max_hr'] = profile.max_hr
            if profile.z2_hr_ceiling: result['z2_hr_ceiling'] = profile.z2_hr_ceiling
            if profile.lt_hr_low: result['lactate_threshold_hr'] = f"{profile.lt_hr_low}-{profile.lt_hr_high} bpm"
            if profile.easy_pace_low: result['easy_pace'] = f"{profile.easy_pace_low} to {profile.easy_pace_high}"
            if profile.tempo_pace_low: result['tempo_pace'] = f"{profile.tempo_pace_low} to {profile.tempo_pace_high}"
            if profile.interval_pace_low: result['interval_pace'] = f"{profile.interval_pace_low} to {profile.interval_pace_high}"
            if profile.race_5k_pace: result['race_5k_pace'] = profile.race_5k_pace
            if profile.max_run_days_per_week: result['max_run_days_per_week'] = profile.max_run_days_per_week
            if profile.preferred_long_run_day: result['preferred_long_run_day'] = profile.preferred_long_run_day
            if profile.availability_json: result['availability'] = profile.availability_json
            if profile.equipment_json: result['equipment'] = profile.equipment_json
            if profile.strength_goal: result['strength_goal'] = profile.strength_goal
            if profile.race_history_json: result['race_history'] = profile.race_history_json
            if profile.notes: result['notes'] = profile.notes

            return {**result, **self._garmin_physiology()}
        finally:
            db.close()

    def _garmin_physiology(self):
        """{'garmin': ...} to add to the profile, or {} with no Garmin data"""
        try:
            conn = sqlite3.connect(f'{self.db_path.resolve().as_uri()}?mode=ro', uri=True)
        except sqlite3.Error:
            return {}  # Garmin not connected yet
        try:
            garmin = garmin_physiology(conn)
        finally:
            conn.close()
        return {'garmin': garmin} if garmin else {}
