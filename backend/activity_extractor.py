"""
Activity data extraction and coaching context gathering.
Extracts comprehensive activity data from garmin.db to JSON files,
and fetches athlete context for coaching analysis.
"""
import sqlite3
import json
from pathlib import Path
from datetime import datetime, timedelta
from database import SessionLocal
from models import AthleteProfile, Goal, TrainingPlan, TrainingWorkout
from weather_enrichment import weather_for
from terrain_elevation import elevation_for
from paths import garmin_db_for


def format_pace(speed_mps):
    """Convert speed in m/s to pace string MM:SS/km"""
    if not speed_mps or speed_mps <= 0:
        return None
    secs = 1000.0 / speed_mps
    mins = int(secs // 60)
    secs = int(secs % 60)
    return f"{mins}:{secs:02d}/km"


def sample_trackpoints(trackpoints, max_points=100):
    """Sample trackpoints evenly, return at most max_points"""
    if not trackpoints or len(trackpoints) <= max_points:
        return trackpoints

    step = len(trackpoints) // max_points
    return trackpoints[::step][:max_points]


def extract_activity_data(user_email: str, activity_id: int, user_id: str = None) -> dict:
    """
    Extract comprehensive activity data from garmin.db to JSON file.
    Returns the extracted data dict and writes to disk.
    """
    garmin_db_path = garmin_db_for(user_email)
    if not garmin_db_path.exists():
        raise FileNotFoundError(f"Garmin database not found: {garmin_db_path}")

    conn = sqlite3.connect(str(garmin_db_path))
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        # Get activity summary
        cursor.execute("""
            SELECT activity_id, activity_name, activity_type, start_time_local,
                   ROUND(distance_meters / 1000.0, 2) as distance_km,
                   duration_seconds, moving_duration_seconds,
                   average_hr, max_hr, average_speed, max_speed,
                   avg_cadence, max_cadence,
                   aerobic_training_effect, anaerobic_training_effect,
                   location_name
            FROM activity WHERE activity_id = ?
        """, (activity_id,))

        row = cursor.fetchone()
        if not row:
            raise ValueError(f"Activity {activity_id} not found")

        row_dict = dict(row)

        # Build summary with normalized keys
        summary = {
            'id': row_dict['activity_id'],
            'name': row_dict['activity_name'],
            'type': row_dict['activity_type'],
            'start_time_local': row_dict['start_time_local'],
            'distance_km': row_dict['distance_km'],
            'duration_seconds': row_dict['duration_seconds'],
            'moving_duration_seconds': row_dict['moving_duration_seconds'],
            'average_hr': row_dict['average_hr'],
            'max_hr': row_dict['max_hr'],
            'average_speed': row_dict['average_speed'],
            'max_speed': row_dict['max_speed'],
            'avg_cadence': row_dict['avg_cadence'],
            'max_cadence': row_dict['max_cadence'],
            'aerobic_training_effect': row_dict['aerobic_training_effect'],
            'anaerobic_training_effect': row_dict['anaerobic_training_effect'],
            # Climb from the terrain under the route (terrain_elevation.py),
            # never the watch's barometric figure. None with no GPS track
            'elevation_gain': None,
            'elevation_loss': None,
            'location_name': row_dict['location_name'],
        }

        terrain = elevation_for(user_id, [activity_id]).get(int(activity_id)) if user_id else None
        if terrain:
            summary['elevation_gain'] = terrain['gain_m']
            summary['elevation_loss'] = terrain['loss_m']

        # Parse dates and times
        activity_date = summary['start_time_local'][:10]  # YYYY-MM-DD
        summary['date'] = activity_date
        summary['start_time'] = summary['start_time_local'][11:19]  # HH:MM:SS

        # Convert speed to pace
        summary['avg_pace'] = format_pace(summary['average_speed'])
        summary['max_pace'] = format_pace(summary['max_speed'])

        # Convert durations to minutes
        summary['duration_minutes'] = round(summary['duration_seconds'] / 60, 1)
        summary['moving_duration_minutes'] = round(summary['moving_duration_seconds'] / 60, 1)

        # Get splits
        cursor.execute("""
            SELECT split_number,
                   ROUND(distance_meters / 1000.0, 2) as km,
                   duration_seconds,
                   average_hr, max_hr, avg_cadence,
                   average_speed, normalized_power
            FROM activity_splits
            WHERE activity_id = ?
            ORDER BY split_number
        """, (activity_id,))

        splits = []
        for split_row in cursor.fetchall():
            split = dict(split_row)
            split['pace'] = format_pace(split['average_speed'])
            splits.append(split)

        # Get HR zones
        cursor.execute("""
            SELECT zone1_seconds, zone2_seconds, zone3_seconds, zone4_seconds, zone5_seconds
            FROM activity_hr_zones
            WHERE activity_id = ?
        """, (activity_id,))

        hr_zone_row = cursor.fetchone()
        hr_zones = {}
        if hr_zone_row:
            hr_zones = {
                'zone1_seconds': hr_zone_row[0] or 0,
                'zone2_seconds': hr_zone_row[1] or 0,
                'zone3_seconds': hr_zone_row[2] or 0,
                'zone4_seconds': hr_zone_row[3] or 0,
                'zone5_seconds': hr_zone_row[4] or 0,
            }

        total_seconds = sum(hr_zones.values())
        if total_seconds > 0:
            hr_zones['zone_distribution_pct'] = [
                round(hr_zones.get(f'zone{i}_seconds', 0) / total_seconds * 100, 1)
                for i in range(1, 6)
            ]
        else:
            hr_zones['zone_distribution_pct'] = [0, 0, 0, 0, 0]

        # Get running dynamics
        cursor.execute("""
            SELECT avg_gct, avg_gct_balance, avg_vert_osc,
                   avg_vert_ratio, avg_stride_len
            FROM running_dynamics WHERE activity_id = ?
        """, (activity_id,))

        dyn_row = cursor.fetchone()
        running_dynamics = None
        if dyn_row:
            running_dynamics = {
                'avg_ground_contact_ms': dyn_row['avg_gct'],
                'ground_contact_balance_pct': dyn_row['avg_gct_balance'],
                'avg_vertical_oscillation_cm': dyn_row['avg_vert_osc'],
                'avg_vertical_ratio_pct': dyn_row['avg_vert_ratio'],
                'avg_stride_length_m': dyn_row['avg_stride_len'],
            }

        # Calculate pace/HR drift (first half vs second half)
        pace_hr_drift = None
        if len(splits) >= 2:
            midpoint = len(splits) // 2
            first_half_pace = splits[midpoint - 1]['pace'] if midpoint > 0 else splits[0]['pace']
            second_half_pace = splits[-1]['pace']
            first_half_hr = sum(s.get('average_hr') or 0 for s in splits[:midpoint]) / max(midpoint, 1)
            second_half_hr = sum(s.get('average_hr') or 0 for s in splits[midpoint:]) / max(len(splits) - midpoint, 1)

            if first_half_hr > 0:
                hr_drift_pct = round((second_half_hr - first_half_hr) / first_half_hr * 100, 1)
            else:
                hr_drift_pct = 0

            pace_hr_drift = {
                'first_half_pace': first_half_pace,
                'second_half_pace': second_half_pace,
                'first_half_hr': round(first_half_hr),
                'second_half_hr': round(second_half_hr),
                'drift_pct': hr_drift_pct
            }

        # Get trackpoints (full resolution for analysis)
        cursor.execute("""
            SELECT seq, timestamp_utc, distance_m, speed_mps, heart_rate_bpm, cadence
            FROM activity_trackpoints
            WHERE activity_id = ?
            ORDER BY seq
        """, (activity_id,))

        all_points = cursor.fetchall()

        # Extract trackpoints at 1-minute intervals for detailed pace analysis
        trackpoints = []
        if all_points:
            # Convert timestamps to timedeltas from start
            start_time = None
            for point in all_points:
                seq, ts, dist, speed, hr, cad = point

                if start_time is None:
                    start_time = ts

                # Calculate elapsed minutes from start
                if isinstance(ts, str):
                    # Parse ISO format timestamp if needed
                    from datetime import datetime as dt
                    ts_dt = dt.fromisoformat(ts.replace('Z', '+00:00'))
                    start_dt = dt.fromisoformat(start_time.replace('Z', '+00:00')) if isinstance(start_time, str) else start_time
                    elapsed_sec = (ts_dt - start_dt).total_seconds()
                else:
                    elapsed_sec = (ts - start_time).total_seconds() if hasattr(ts, 'total_seconds') else 0

                elapsed_min = round(elapsed_sec / 60, 1)

                # Round to nearest minute for interval extraction
                minute_rounded = round(elapsed_min)

                # Only keep points at minute boundaries (avoid duplicates)
                if not trackpoints or trackpoints[-1]['elapsed_min'] < minute_rounded:
                    trackpoints.append({
                        'elapsed_min': minute_rounded,
                        'distance_km': round((dist or 0) / 1000, 2),
                        'pace': format_pace(speed),
                        'hr': hr,
                        'cadence': cad,
                    })

            # Ensure we have final point
            if all_points and (not trackpoints or trackpoints[-1]['elapsed_min'] < summary['duration_minutes']):
                final = all_points[-1]
                trackpoints.append({
                    'elapsed_min': round(summary['duration_minutes']),
                    'distance_km': round((final[2] or 0) / 1000, 2),
                    'pace': format_pace(final[3]),
                    'hr': final[4],
                    'cadence': final[5],
                })

        # Open-Meteo weather from app.db. Not the watch's temperature, which
        # is the wrist's, nor garmin.db's activity_weather (airport station, °F)
        weather = weather_for(user_id, activity_id) if user_id else None

        # Build output structure
        data = {
            'activity_id': activity_id,
            'extracted_at': datetime.utcnow().isoformat() + 'Z',
            'summary': summary,
            'splits': splits,
            'hr_zones': hr_zones,
            'running_dynamics': running_dynamics,
            'pace_hr_drift': pace_hr_drift,
            'trackpoints_sampled': trackpoints,
            'weather': weather,
        }

        # Write to file
        analysis_dir = garmin_db_path.parent / 'analysis'
        analysis_dir.mkdir(exist_ok=True)
        output_path = analysis_dir / f'{activity_id}.json'

        with open(output_path, 'w') as f:
            json.dump(data, f, indent=2)

        return data

    finally:
        conn.close()


def _workout_for(db, user_id, activity_id, day):
    """The planned workout an activity was for: the one matched to it (in any of
    the athlete's plans, newest first), else the active plan's session that day,
    unless a different activity was matched to that session"""
    from optional_session import planned_session
    matched = (db.query(TrainingWorkout)
               .join(TrainingPlan, TrainingPlan.id == TrainingWorkout.plan_id)
               .filter(TrainingPlan.user_id == user_id,
                       TrainingWorkout.actual_activity_id == str(activity_id))
               .order_by(TrainingPlan.created_at.desc()).first())
    if matched:
        return matched
    planned = planned_session(db, user_id, day)
    return None if planned and planned.actual_activity_id else planned


def get_coaching_context(user_id: str, activity_id: int, activity_date: str) -> dict:
    """
    Get athlete profile, current goal, training plan, and activity intent
    to provide coaching context for analysis.
    """
    db = SessionLocal()
    try:
        # Get athlete profile
        profile = db.query(AthleteProfile).filter(
            AthleteProfile.user_id == user_id
        ).first()

        athlete = {}
        if profile:
            if profile.date_of_birth:
                try:
                    dob = datetime.strptime(profile.date_of_birth, '%Y-%m-%d')
                    athlete['age'] = (datetime.now() - dob).days // 365
                except ValueError:
                    pass
            if profile.max_hr:
                athlete['max_hr'] = profile.max_hr
            if profile.z2_hr_ceiling:
                athlete['z2_ceiling'] = profile.z2_hr_ceiling
            if profile.lt_hr_low and profile.lt_hr_high:
                athlete['lt_hr_range'] = f"{profile.lt_hr_low}-{profile.lt_hr_high}"
            if profile.easy_pace_low and profile.easy_pace_high:
                athlete['easy_pace'] = f"{profile.easy_pace_low}-{profile.easy_pace_high}/km"
            if profile.tempo_pace_low and profile.tempo_pace_high:
                athlete['tempo_pace'] = f"{profile.tempo_pace_low}-{profile.tempo_pace_high}/km"
            if profile.interval_pace_low and profile.interval_pace_high:
                athlete['interval_pace'] = f"{profile.interval_pace_low}-{profile.interval_pace_high}/km"
            if profile.race_5k_pace:
                athlete['race_5k_pace'] = profile.race_5k_pace

        # Get current goal
        goal = db.query(Goal).filter(
            Goal.user_id == user_id,
            Goal.status == 'active'
        ).order_by(Goal.race_date).first()

        current_goal = None
        current_plan = None
        if goal:
            current_goal = {
                'race': goal.race_distance,
                'target_time': _format_seconds(goal.target_time_seconds),
                'race_date': goal.race_date.strftime('%Y-%m-%d'),
                'weeks_until_race': max(0, (goal.race_date.date() - datetime.now().date()).days // 7),
            }

            # Get linked training plan
            current_plan = db.query(TrainingPlan).filter(
                TrainingPlan.goal_id == goal.id,
                TrainingPlan.status == 'active'
            ).first()

        # Get activity intent (check if this activity was a planned workout)
        activity_intent = None
        activity_date_dt = datetime.strptime(activity_date, '%Y-%m-%d').date()

        workout = _workout_for(db, user_id, activity_id, activity_date_dt)

        if workout:
            activity_intent = {
                'source': 'training_plan',
                'planned_workout': {
                    'type': workout.workout_type,
                    'description': workout.description,
                    'target_pace': workout.target_pace,
                    'distance_km': workout.distance_km,
                    'intervals': workout.intervals,
                },
            }
        else:
            activity_intent = {
                'source': 'ad_hoc',
            }

        # Calculate training context
        training_context = None
        if current_plan:
            plan_start = current_plan.start_date.date()
            days_since_start = (activity_date_dt - plan_start).days
            week_number = (days_since_start // 7) + 1

            # Calculate weekly volume so far
            week_start = activity_date_dt - timedelta(days=activity_date_dt.weekday())
            week_end = week_start + timedelta(days=6)

            # This is a rough calculation without Garmin data access
            training_context = {
                'plan_week': week_number,
                'plan_phase': current_plan.phase_type,
            }

        return {
            'athlete': athlete,
            'current_goal': current_goal,
            'activity_intent': activity_intent,
            'training_context': training_context,
        }

    finally:
        db.close()


def _format_seconds(seconds):
    """Format seconds to MM:SS or H:MM:SS"""
    if not seconds:
        return None
    s = int(seconds)
    h = s // 3600
    m = (s % 3600) // 60
    sec = s % 60
    if h:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m}:{sec:02d}"
