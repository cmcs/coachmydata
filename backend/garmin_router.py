"""
Garmin data router - queries user's Garmin database
"""
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta

from paths import garmin_db_for
from starred import set_starred, starred_ids
from terrain_elevation import elevation_for

# Garmin typeKeys for time on foot that isn't running: walking, hiking,
# casual_walking, speed_walking, mountaineering...
WALK_HIKE_SQL = ("(activity_type LIKE '%walk%' OR activity_type LIKE '%hik%'"
                 " OR activity_type = 'mountaineering')")
RUN_SQL = "activity_type LIKE '%running%'"


class GarminRouter:
    """Routes queries to the correct user's Garmin database"""

    def __init__(self, user, user_settings):
        self.user = user
        self.settings = user_settings
        self.db_path = garmin_db_for(user.email)

    def _get_connection(self):
        """Get SQLite connection to user's Garmin database"""
        if not self.db_path.exists():
            raise FileNotFoundError(f"Garmin database not found: {self.db_path}")
        return sqlite3.connect(str(self.db_path))

    def get_personal_records(self):
        """Get user's personal records from Garmin's official PR data"""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Query PRs using Garmin's pr_type codes
        # Only use PRs with valid activity links (activity_id > 0)
        cursor.execute("""
            SELECT pr_type, display_name, value, activity_id, pr_date
            FROM personal_record
            WHERE activity_id > 0
            AND pr_type IS NOT NULL
            ORDER BY pr_type
        """)

        def format_time(seconds):
            """Convert seconds to formatted time"""
            total_seconds = int(seconds)
            hours = total_seconds // 3600
            minutes = (total_seconds % 3600) // 60
            secs = total_seconds % 60

            if hours > 0:
                return f"{hours}:{minutes:02d}:{secs:02d}"
            else:
                return f"{minutes}:{secs:02d}"

        # Garmin PR type mapping (from actual data)
        pr_type_map = {
            '1': '1km',      # Fastest 1 km
            '2': '1mi',      # Fastest 1 mile (NOT 1km)
            '3': '5k',       # Fastest 5K
            '4': '10k',      # Fastest 10K
            '5': 'half',     # Best Half Marathon
            '6': 'marathon', # Best Marathon
            '12': 'half',    # Alternative Half Marathon code
            '13': 'marathon' # Alternative Marathon code
        }

        records = {}
        for row in cursor.fetchall():
            pr_type, display_name, value, activity_id, pr_date = row

            # Map pr_type to distance key
            key = pr_type_map.get(pr_type)
            if not key:
                continue

            # Only keep the fastest time for each distance
            if key not in records or value < records[key]['value']:
                records[key] = {
                    'value': value,
                    'formatted': format_time(value),
                    'activity_id': activity_id,
                    'date': pr_date,
                    'name': display_name
                }

        # Fallback: compute fastest 1km from activity splits (handles stale Garmin API data)
        cursor.execute("""
            SELECT s.average_speed, a.start_time_local, a.activity_id
            FROM activity_splits s
            JOIN activity a ON s.activity_id = a.activity_id
            WHERE a.activity_type LIKE '%running%'
            AND s.distance_meters BETWEEN 950 AND 1050
            AND s.average_speed IS NOT NULL
            ORDER BY s.average_speed DESC
            LIMIT 1
        """)
        fastest_split = cursor.fetchone()
        if fastest_split:
            speed, date_str, act_id = fastest_split
            if speed > 0:
                split_time_secs = 1000.0 / speed
                existing = records.get('1km')
                if not existing or split_time_secs < existing['value']:
                    records['1km'] = {
                        'value': split_time_secs,
                        'formatted': format_time(split_time_secs),
                        'activity_id': act_id,
                        'date': date_str[:10] if date_str else None,
                        'name': 'Fastest 1 KM (from split)'
                    }

        conn.close()
        return records

    def get_weekly_summary(self):
        """Get this week's summary stats (RUNNING ONLY)"""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Get last 7 days
        week_ago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')

        # Total distance this week (running only)
        cursor.execute("""
            SELECT
                COUNT(*) as activities,
                ROUND(SUM(distance_meters) / 1000.0, 1) as total_km,
                SUM(duration_seconds) as total_seconds
            FROM activity
            WHERE start_time_local >= ?
            AND activity_type = 'running'
        """, (week_ago,))

        row = cursor.fetchone()
        activities, total_km, total_seconds = row or (0, 0.0, 0)
        elevation_gain = self._terrain_gain(
            cursor, "start_time_local >= ? AND activity_type = 'running'", (week_ago,))

        # Calculate hours/minutes
        total_minutes = int(total_seconds / 60) if total_seconds else 0
        hours = total_minutes // 60
        minutes = total_minutes % 60

        conn.close()

        return {
            'activities': activities or 0,
            'distance_km': total_km or 0.0,
            'duration': f"{hours}h {minutes}m" if hours else f"{minutes}m",
            'elevation_gain': elevation_gain
        }

    def get_todays_health(self):
        """Get today's health metrics"""
        conn = self._get_connection()
        cursor = conn.cursor()

        today = datetime.now().strftime('%Y-%m-%d')

        # Steps today
        cursor.execute("SELECT total_steps FROM steps WHERE calendar_date = ?", (today,))
        steps_row = cursor.fetchone()
        steps = steps_row[0] if steps_row else 0

        # Resting HR today
        cursor.execute("SELECT resting_hr FROM heart_rate WHERE calendar_date = ?", (today,))
        hr_row = cursor.fetchone()
        resting_hr = hr_row[0] if hr_row else None

        # Body battery - get most recent value
        try:
            cursor.execute("""
                SELECT most_recent
                FROM body_battery
                WHERE calendar_date = ?
                LIMIT 1
            """, (today,))
            bb_row = cursor.fetchone()
            body_battery = bb_row[0] if bb_row else None
        except:
            body_battery = None

        # Sleep last night
        cursor.execute("""
            SELECT sleep_time_seconds
            FROM sleep
            WHERE calendar_date >= date(?, '-1 day')
            ORDER BY calendar_date DESC
            LIMIT 1
        """, (today,))
        sleep_row = cursor.fetchone()

        sleep_hours = None
        if sleep_row and sleep_row[0]:
            sleep_hours = round(sleep_row[0] / 3600.0, 1)

        # HRV today (get last night's average)
        try:
            cursor.execute("""
                SELECT last_night_avg
                FROM hrv
                WHERE calendar_date = ?
                ORDER BY calendar_date DESC
                LIMIT 1
            """, (today,))
            hrv_row = cursor.fetchone()
            hrv = hrv_row[0] if hrv_row else None
        except:
            hrv = None

        # Weekly averages (last 7 days)
        week_ago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')

        # Average RHR (last 7 days)
        cursor.execute("""
            SELECT AVG(resting_hr)
            FROM heart_rate
            WHERE calendar_date >= ? AND resting_hr IS NOT NULL
        """, (week_ago,))
        avg_rhr_row = cursor.fetchone()
        avg_resting_hr = round(avg_rhr_row[0]) if avg_rhr_row and avg_rhr_row[0] else None

        # Average sleep (last 7 days)
        cursor.execute("""
            SELECT AVG(sleep_time_seconds)
            FROM sleep
            WHERE calendar_date >= ? AND sleep_time_seconds IS NOT NULL
        """, (week_ago,))
        avg_sleep_row = cursor.fetchone()
        avg_sleep_hours = round(avg_sleep_row[0] / 3600.0, 1) if avg_sleep_row and avg_sleep_row[0] else None

        # Average HRV (last 7 days - using last_night_avg)
        try:
            cursor.execute("""
                SELECT AVG(last_night_avg)
                FROM hrv
                WHERE calendar_date >= ? AND last_night_avg IS NOT NULL
            """, (week_ago,))
            avg_hrv_row = cursor.fetchone()
            avg_hrv = round(avg_hrv_row[0]) if avg_hrv_row and avg_hrv_row[0] else None
        except:
            avg_hrv = None

        conn.close()

        return {
            'steps': steps,
            'resting_hr': resting_hr,
            'hrv': hrv,
            'body_battery': body_battery,
            'sleep_hours': sleep_hours,
            'avg_resting_hr_7d': avg_resting_hr,
            'avg_hrv_7d': avg_hrv,
            'avg_sleep_hours_7d': avg_sleep_hours
        }

    def get_recent_activities(self, limit=5):
        """Get the most recent activities"""
        stars = starred_ids(self.user.id)
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                activity_id,
                activity_name,
                activity_type,
                start_time_local,
                ROUND(distance_meters / 1000.0, 2) as distance_km,
                duration_seconds,
                ROUND(average_hr, 0) as avg_hr
            FROM activity
            ORDER BY start_time_local DESC
            LIMIT ?
        """, (limit,))

        activities = []
        for row in cursor.fetchall():
            activity_id, name, atype, start_time, distance_km, duration, avg_hr = row

            # Format duration
            minutes = int(duration / 60) if duration else 0
            hours = minutes // 60
            mins = minutes % 60
            duration_str = f"{hours}h {mins}m" if hours else f"{mins}m"

            activities.append({
                'id': activity_id,
                'name': name,
                'type': atype,
                'start_time': start_time,
                'distance_km': distance_km or 0,
                'duration': duration_str,
                'avg_hr': int(avg_hr) if avg_hr else None,
                'elevation_gain': None,
                'starred': activity_id in stars
            })

        self._add_rowing(conn, activities)
        self._add_elevation(activities)
        conn.close()
        return activities

    def get_starred_activities(self):
        """Get all starred activities"""
        stars = starred_ids(self.user.id)
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                activity_id,
                activity_name,
                activity_type,
                start_time_local,
                ROUND(distance_meters / 1000.0, 2) as distance_km,
                duration_seconds,
                ROUND(average_hr, 0) as avg_hr
            FROM activity
            WHERE activity_id IN (SELECT value FROM json_each(?))
            ORDER BY start_time_local DESC
        """, (json.dumps(sorted(stars)),))

        activities = []
        for row in cursor.fetchall():
            activity_id, name, atype, start_time, distance_km, duration, avg_hr = row
            minutes = int(duration / 60) if duration else 0
            hours = minutes // 60
            mins = minutes % 60
            duration_str = f"{hours}h {mins}m" if hours else f"{mins}m"

            activities.append({
                'id': activity_id,
                'name': name,
                'type': atype,
                'start_time': start_time,
                'distance_km': distance_km or 0,
                'duration': duration_str,
                'avg_hr': int(avg_hr) if avg_hr else None,
                'elevation_gain': None,
                'starred': activity_id in stars
            })

        self._add_rowing(conn, activities)
        self._add_elevation(activities)
        conn.close()
        return activities

    def get_all_activities(self):
        """Get all activities ever recorded"""
        stars = starred_ids(self.user.id)
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                activity_id,
                activity_name,
                activity_type,
                start_time_local,
                ROUND(distance_meters / 1000.0, 2) as distance_km,
                duration_seconds,
                ROUND(average_hr, 0) as avg_hr
            FROM activity
            ORDER BY start_time_local DESC
        """)

        activities = []
        for row in cursor.fetchall():
            activity_id, name, atype, start_time, distance_km, duration, avg_hr = row
            minutes = int(duration / 60) if duration else 0
            hours = minutes // 60
            mins = minutes % 60
            duration_str = f"{hours}h {mins}m" if hours else f"{mins}m"

            activities.append({
                'id': activity_id,
                'name': name,
                'type': atype,
                'start_time': start_time,
                'distance_km': distance_km or 0,
                'duration': duration_str,
                'avg_hr': int(avg_hr) if avg_hr else None,
                'elevation_gain': None,
                'starred': activity_id in stars
            })

        self._add_rowing(conn, activities)
        self._add_elevation(activities)
        conn.close()
        return activities

    def search_activities(self, from_date=None, to_date=None, activity_type=None, search_term=None, limit=50, offset=0):
        """Search activities by date range, type, and name"""
        stars = starred_ids(self.user.id)
        conn = self._get_connection()
        cursor = conn.cursor()

        query = """
            SELECT
                activity_id,
                activity_name,
                activity_type,
                start_time_local,
                ROUND(distance_meters / 1000.0, 2) as distance_km,
                duration_seconds,
                ROUND(average_hr, 0) as avg_hr
            FROM activity
            WHERE 1=1
        """
        params = []

        if from_date:
            query += " AND DATE(start_time_local) >= ?"
            params.append(from_date)

        if to_date:
            query += " AND DATE(start_time_local) <= ?"
            params.append(to_date)

        if activity_type:
            query += " AND activity_type = ?"
            params.append(activity_type)

        if search_term:
            query += " AND activity_name LIKE ?"
            params.append(f"%{search_term}%")

        query += " ORDER BY start_time_local DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)

        activities = []
        for row in cursor.fetchall():
            activity_id, name, atype, start_time, distance_km, duration, avg_hr = row
            minutes = int(duration / 60) if duration else 0
            hours = minutes // 60
            mins = minutes % 60
            duration_str = f"{hours}h {mins}m" if hours else f"{mins}m"

            activities.append({
                'id': activity_id,
                'name': name,
                'type': atype,
                'start_time': start_time,
                'distance_km': distance_km or 0,
                'duration': duration_str,
                'avg_hr': int(avg_hr) if avg_hr else None,
                'elevation_gain': None,
                'starred': activity_id in stars
            })

        self._add_rowing(conn, activities)
        self._add_elevation(activities)
        conn.close()
        return activities

    def get_training_status(self):
        """Get training status and VO2 max"""
        conn = self._get_connection()
        cursor = conn.cursor()

        result = {}

        # Try to get training status - may not exist
        try:
            cursor.execute("""
                SELECT calendar_date
                FROM training_status
                ORDER BY calendar_date DESC
                LIMIT 1
            """)
            status_row = cursor.fetchone()
            if status_row:
                result['last_updated'] = status_row[0]
        except:
            pass

        # Try to get VO2 max - check actual columns
        try:
            cursor.execute("""
                SELECT generic, running
                FROM vo2max
                ORDER BY calendar_date DESC
                LIMIT 1
            """)
            vo2_row = cursor.fetchone()
            if vo2_row:
                result['vo2max_generic'] = vo2_row[0]
                result['vo2max_running'] = vo2_row[1]
        except:
            pass

        conn.close()
        return result

    def get_race_predictions(self):
        """Get Garmin's estimated race times"""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Get latest race predictions
        cursor.execute("""
            SELECT time_5k, time_10k, time_half_marathon, time_marathon, calendar_date
            FROM race_predictions
            ORDER BY calendar_date DESC
            LIMIT 1
        """)

        row = cursor.fetchone()
        conn.close()

        if not row:
            return {}

        race_5k, race_10k, race_half, race_marathon, date = row

        def format_time(seconds):
            """Convert seconds to formatted time"""
            if not seconds:
                return None
            total_seconds = int(seconds)
            hours = total_seconds // 3600
            minutes = (total_seconds % 3600) // 60
            secs = total_seconds % 60

            if hours > 0:
                return f"{hours}:{minutes:02d}:{secs:02d}"
            else:
                return f"{minutes}:{secs:02d}"

        return {
            '5k': format_time(race_5k) if race_5k else None,
            '10k': format_time(race_10k) if race_10k else None,
            'half': format_time(race_half) if race_half else None,
            'marathon': format_time(race_marathon) if race_marathon else None,
            'date': date,
            'trends': self._race_prediction_trends(
                date, {'5k': race_5k, '10k': race_10k, 'half': race_half, 'marathon': race_marathon}),
        }

    # Trend markers on the dashboard's Est: times: the latest prediction against
    # Garmin's prediction 28 days earlier; under 0.5% either way is flat. The
    # marker's popover adds the last 6 months: every daily prediction, and the
    # change over 28 days, 3 months and 6 months
    TREND_DAYS = 28
    TREND_FLAT_PCT = 0.5
    TREND_PERIODS = (('28 days', '-28 days'), ('3 months', '-3 months'), ('6 months', '-6 months'))
    DISTANCE_COLUMNS = (('5k', 'time_5k'), ('10k', 'time_10k'),
                        ('half', 'time_half_marathon'), ('marathon', 'time_marathon'))

    def _race_prediction_trends(self, latest_date, latest):
        """Per distance: {delta_s, pct, direction ('faster'|'slower'|'flat'), since,
        changes: [the same plus label, for each of TREND_PERIODS],
        history: [[date, seconds], ...] over the last 6 months}.
        Each comparison is with the newest prediction on or before that period
        before the latest one. No entry when there's no prediction 28 days back
        or either time is missing; a longer period without one is left out."""
        if not latest_date:
            return {}
        conn = self._get_connection()
        try:
            earlier = {}
            for label, modifier in self.TREND_PERIODS:
                earlier[label] = conn.execute("""
                    SELECT time_5k, time_10k, time_half_marathon, time_marathon, calendar_date
                    FROM race_predictions
                    WHERE calendar_date <= date(?, ?)
                    ORDER BY calendar_date DESC
                    LIMIT 1
                """, (latest_date, modifier)).fetchone()
            history_rows = conn.execute("""
                SELECT calendar_date, time_5k, time_10k, time_half_marathon, time_marathon
                FROM race_predictions
                WHERE calendar_date >= date(?, '-6 months') AND calendar_date <= ?
                ORDER BY calendar_date
            """, (latest_date, latest_date)).fetchall()
        finally:
            conn.close()

        def compare(now, row, index):
            then = row[index] if row else None
            if not now or not then:
                return None
            delta = int(round(now - then))
            pct = 100.0 * delta / then
            if abs(pct) < self.TREND_FLAT_PCT:
                direction = 'flat'
            else:
                direction = 'faster' if delta < 0 else 'slower'
            return {'delta_s': delta, 'pct': round(pct, 1),
                    'direction': direction, 'since': row[4]}

        trends = {}
        for index, (key, _) in enumerate(self.DISTANCE_COLUMNS):
            now = latest.get(key)
            marker = compare(now, earlier['28 days'], index)
            if not marker:
                continue
            changes = []
            for label, _ in self.TREND_PERIODS:
                change = compare(now, earlier[label], index)
                if change:
                    changes.append({'label': label, **change})
            marker['changes'] = changes
            marker['history'] = [[r[0], int(round(r[index + 1]))]
                                 for r in history_rows if r[index + 1]]
            trends[key] = marker
        return trends

    def get_activities_by_date_range(self, start_date, end_date):
        """Get activities within a date range"""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                activity_id,
                activity_name,
                activity_type,
                start_time_local,
                ROUND(distance_meters / 1000.0, 2) as distance_km,
                duration_seconds,
                ROUND(average_hr, 0) as avg_hr
            FROM activity
            WHERE DATE(start_time_local) BETWEEN ? AND ?
            ORDER BY start_time_local DESC
        """, (start_date, end_date))

        activities = []
        for row in cursor.fetchall():
            activity_id, name, atype, start_time, distance_km, duration, avg_hr = row
            minutes = int(duration / 60) if duration else 0
            hours = minutes // 60
            mins = minutes % 60
            duration_str = f"{hours}h {mins}m" if hours else f"{mins}m"

            activities.append({
                'id': activity_id,
                'name': name,
                'type': atype,
                'start_time': start_time,
                'distance_km': distance_km or 0,
                'duration': duration_str,
                'avg_hr': int(avg_hr) if avg_hr else None,
                'elevation_gain': None,
            })

        self._add_rowing(conn, activities)
        self._add_elevation(activities)
        conn.close()
        return activities

    def get_weekly_summary_offset(self, weeks_ago=0):
        """Get weekly summary for a specific week (RUNNING ONLY, Monday-Sunday)"""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Calculate date range aligned to Monday-Sunday weeks
        today = datetime.now()

        # Get the Monday of the current week (weekday() returns 0=Monday, 6=Sunday)
        current_monday = today - timedelta(days=today.weekday())

        # Go back weeks_ago weeks from current Monday
        week_monday = current_monday - timedelta(weeks=weeks_ago)
        week_sunday = week_monday + timedelta(days=6)

        start_date = week_monday.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = week_sunday.replace(hour=23, minute=59, second=59, microsecond=999999)

        cursor.execute("""
            SELECT
                COUNT(*) as activities,
                ROUND(SUM(distance_meters) / 1000.0, 1) as total_km,
                SUM(duration_seconds) as total_seconds
            FROM activity
            WHERE start_time_local BETWEEN ? AND ?
            AND activity_type = 'running'
        """, (start_date.strftime('%Y-%m-%d %H:%M:%S'), end_date.strftime('%Y-%m-%d %H:%M:%S')))

        row = cursor.fetchone()
        activities, total_km, total_seconds = row or (0, 0.0, 0)
        elevation_gain = self._terrain_gain(
            cursor, "start_time_local BETWEEN ? AND ? AND activity_type = 'running'",
            (start_date.strftime('%Y-%m-%d %H:%M:%S'), end_date.strftime('%Y-%m-%d %H:%M:%S')))

        # Walking and hiking are not running volume, but the distance is real
        # load on the legs — kept separate so running km stay comparable.
        cursor.execute(f"""
            SELECT COUNT(*), ROUND(COALESCE(SUM(distance_meters), 0) / 1000.0, 1)
            FROM activity
            WHERE start_time_local BETWEEN ? AND ?
            AND {WALK_HIKE_SQL}
        """, (start_date.strftime('%Y-%m-%d %H:%M:%S'), end_date.strftime('%Y-%m-%d %H:%M:%S')))
        walk_hike_count, walk_hike_km = cursor.fetchone() or (0, 0.0)

        rowing_week = self._rowing_totals(cursor, start_date, end_date)

        total_minutes = int(total_seconds / 60) if total_seconds else 0
        hours = total_minutes // 60
        minutes = total_minutes % 60

        conn.close()

        return {
            'activities': activities or 0,
            'distance_km': total_km or 0.0,
            'duration': f"{hours}h {minutes}m" if hours else f"{minutes}m",
            'elevation_gain': elevation_gain,
            'walk_hike_count': walk_hike_count or 0,
            'walk_hike_km': walk_hike_km or 0.0,
            **rowing_week,
            'week_start': start_date.strftime('%Y-%m-%d'),
            'week_end': end_date.strftime('%Y-%m-%d')
        }

    def _add_elevation(self, activities):
        """Each activity's climb from the terrain under its route
        (terrain_elevation.py). The watch's barometric elevation_gain drifts
        by hundreds of metres, so it's never shown: no GPS track, no figure"""
        terrain = elevation_for(self.user.id, [a.get('id') or a.get('activity_id') for a in activities])
        for a in activities:
            elev = terrain.get(a.get('id') or a.get('activity_id'))
            a['elevation_gain'] = round(elev['gain_m']) if elev else None

    def _terrain_gain(self, cursor, where, params):
        """Summed terrain climb of the activities matching `where`, or None
        when none of them has a figure"""
        cursor.execute(f"SELECT activity_id FROM activity WHERE {where}", params)
        terrain = elevation_for(self.user.id, [r[0] for r in cursor.fetchall()])
        return round(sum(e['gain_m'] for e in terrain.values())) if terrain else None

    @staticmethod
    def _add_rowing(conn, activities):
        """Give rowing activities their own measures (split /500m, stroke rate);
        everything else is left as is"""
        import rowing
        ids = [a.get('id') or a.get('activity_id') for a in activities
               if rowing.row_kind(a.get('type'))]
        if not ids:
            return
        try:
            sessions = {s['activity_id']: s for s in rowing.fetch_sessions(
                conn, f"activity_id IN ({','.join('?' * len(ids))})", tuple(ids))}
        except sqlite3.Error:
            return  # an older DB without lap data; the list still works
        for a in activities:
            s = sessions.get(a.get('id') or a.get('activity_id'))
            if s:
                a['rowing'] = {k: s[k] for k in ('kind', 'split', 'spm', 'max_spm', 'distance_estimated')}

    @staticmethod
    def _rowing_totals(cursor, start, end):
        """Erg + water sessions between two datetimes. Only water km is measured;
        an unpaired watch's erg distance is an estimate, so it isn't summed."""
        from rowing import ERG_SQL, WATER_SQL, ROW_SQL
        cursor.execute(f"""
            SELECT COUNT(*),
                   COALESCE(SUM({ERG_SQL}), 0),
                   COALESCE(SUM({WATER_SQL}), 0),
                   COALESCE(SUM(duration_seconds), 0),
                   COALESCE(SUM(CASE WHEN {WATER_SQL} THEN distance_meters END), 0)
            FROM activity
            WHERE start_time_local BETWEEN ? AND ? AND {ROW_SQL}
        """, (start.strftime('%Y-%m-%d %H:%M:%S'), end.strftime('%Y-%m-%d %H:%M:%S')))
        count, erg, water, seconds, water_m = cursor.fetchone()
        return {
            'row_sessions': count or 0,
            'erg_sessions': erg,
            'water_sessions': water,
            'row_minutes': round(seconds / 60),
            'water_row_km': round(water_m / 1000, 1),
        }

    def has_recent_running(self, days=28):
        """Any run in the last `days` days"""
        conn = self._get_connection()
        try:
            since = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
            row = conn.execute(f"SELECT 1 FROM activity WHERE {RUN_SQL} AND start_time_local >= ? LIMIT 1",
                               (since,)).fetchone()
        finally:
            conn.close()
        return row is not None

    def get_weekly_rowing_summary(self):
        """Last 7 days of rowing, for the dashboard"""
        conn = self._get_connection()
        try:
            end = datetime.now()
            totals = self._rowing_totals(conn.cursor(), end - timedelta(days=7), end)
        finally:
            conn.close()
        hours, minutes = divmod(totals['row_minutes'], 60)
        return {**totals, 'duration': f"{hours}h {minutes}m" if hours else f"{minutes}m"}

    def get_health_metrics_for_date(self, date):
        """Get health metrics for a specific date"""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT total_steps FROM steps WHERE calendar_date = ?", (date,))
        steps_row = cursor.fetchone()
        steps = steps_row[0] if steps_row else 0

        cursor.execute("SELECT resting_hr FROM heart_rate WHERE calendar_date = ?", (date,))
        hr_row = cursor.fetchone()
        resting_hr = hr_row[0] if hr_row else None

        cursor.execute("""
            SELECT sleep_time_seconds
            FROM sleep
            WHERE calendar_date = ?
        """, (date,))
        sleep_row = cursor.fetchone()
        sleep_hours = round(sleep_row[0] / 3600.0, 1) if sleep_row and sleep_row[0] else None

        conn.close()

        return {
            'date': date,
            'steps': steps,
            'resting_hr': resting_hr,
            'sleep_hours': sleep_hours
        }

    def star_activity(self, activity_id):
        """Star an activity (kept in app.db)"""
        return self._set_star(activity_id, True)

    def unstar_activity(self, activity_id):
        """Unstar an activity"""
        return self._set_star(activity_id, False)

    def _set_star(self, activity_id, starred):
        conn = self._get_connection()
        try:
            row = conn.execute("""
                SELECT activity_id, activity_name, start_time_local, ROUND(distance_meters/1000.0, 2)
                FROM activity WHERE activity_id = ?
            """, (activity_id,)).fetchone()
        finally:
            conn.close()
        if not row:
            return {'error': f'Activity {activity_id} not found'}
        set_starred(self.user.id, row[0], starred)
        return {
            'activity_id': row[0],
            'name': row[1],
            'date': row[2],
            'distance_km': row[3],
            'starred': starred
        }
