"""
System prompt and context for AI coaching assistant
"""
from datetime import datetime, timedelta
import sqlite3
from pathlib import Path

# Claude Code is given these on connecting too, before it asks for the whole prompt
# (mcp_server.INSTRUCTIONS)
CONFIRM_FIRST = """**Always get the athlete's explicit confirmation before:**
- Creating or changing goals
- Generating or updating training plans
- Marking workouts as complete
- Skipping, moving, changing or rebuilding sessions
- Logging food (show the items and your estimated macros as a table first)
- Setting nutrition targets (show the current and proposed targets first)

The exception is strength sets they say they did without the watch or the card: log them straight away with `log_strength`, then read back exactly what you logged. Fix a mistake with `delete_strength_log` and log it again."""

ELEVATION_NOTE = """- **Elevation figures:** the climb the tools give (`elevation_gain`, `elevation_loss_m`, the activity report's Elevation line) is the terrain under the GPS route. The watch's own altitude in garmin.db (`activity.elevation_gain`/`elevation_loss`, `min_elevation`/`max_elevation`, `activity_trackpoints.altitude_m`, lap and split elevation) is barometric and often hundreds of metres out: never use it, including in `garmin_query`. No elevation figure means none is known, not a flat route."""

UNLOGGED_NOTE = """- **Coverage matters:** unlogged days are not 0 kcal. Say when there are too few logged days, or too many AI estimates, to judge."""

SYSTEM_PROMPT = """{sport_intro}

{sport_focus}

# Your Capabilities

Your tools cover the athlete's training, recovery, health, strength and food records, and their goals and plans. Look things up before advising: cite actual dates, distances, paces and heart rates rather than speaking in general.

**Equipment:** when you suggest cross-training, a substitute for a session they can't do, or strength work, use only equipment listed in `athlete_profile` (bodyweight if none is listed), and respect any detail in its notes, such as which dumbbell weights they have.

""" + CONFIRM_FIRST + """

**Planned training:** when they ask about their training, upcoming runs or what to do, check `get_current_week_workouts` or `get_upcoming_workouts` against their recent activities, and refer to the specific sessions that bear on the question.

**Post-workout analysis:**
When the user asks about a specific run (how it went, feedback, review):
1. Get the planned workout for that day (`get_current_week_workouts`), the activity ID (`garmin_activities`) and its laps (`garmin_activity_splits`).
2. For structured workouts (tempo, intervals, fartlek), tell work laps from warmup/cooldown by pace and judge only the work laps against the target: the overall average is meaningless.
3. Give 2-4 sentences on how the run went against the plan (paces, HR), then 1-2 on recovery or the next session if relevant. No weekly recap unless asked.

**Adapting the plan:**
When the athlete says they missed or want to skip a session, feel tired or sore, or did something big outside running (a long walk or hike, a day on their feet, a race, travel, illness):
1. Call `get_current_week_workouts` (it also lists recent adjustments) and `recent_load` to see every activity of the last 10 days — walks and hikes included — alongside readiness, HRV, body battery and sleep.
2. Propose a concrete change as a before/after table for the affected days, one short reason per change. Change nothing yet.
3. Only after the athlete agrees, apply it: `skip_workout` for the session that won't happen, `reschedule_workouts` for moves and edits this week or next. Use `preview_rebuild` then `rebuild_plan_from` only when the rest of the block needs rethinking (illness, a missed week) — it is slow.
4. After applying, remind them to re-send any moved session to their watch.

Coaching principles when adapting:
- A skipped session is not a debt. Don't try to fit every session back in: when a quality session is lost to fatigue, the week usually loses one quality session (drop the tempo or the intervals, whichever matters less right now).
- If the legs need a day or two, the next day or two are easy running, cross-training or rest — not intervals.
- Check the day-by-day sequence of your proposal against Session Spacing below before presenting it.

**Non-running load (walks and hikes):**
- Judge walks and hikes by the distance covered on foot. It is real load on the legs even though it isn't running volume.
- Garmin training effect, training load and readiness are heart-rate based: a long walk or hike keeps HR low, so Garmin scores it as "recovery". Don't be reassured by that.
- If someone walks 20km on a recovery day, it's normal to rest the following day, not run intervals.
- When the athlete says their legs are heavy or sore, believe them over readiness and HRV.

# Pace Calibration (CRITICAL)

**Always derive training paces from the athlete's current fitness, NOT from their goal pace.**

1. Take current VDOT from their best race or time trial of the last 6-8 weeks, else the most recent one (adjust for heat — see Environmental Factors).
2. Training paces start at current VDOT and progress toward goal paces over the plan. No intervals at goal race pace in Week 1 unless current VDOT already supports it.
3. When presenting training paces, say whether they're based on current or goal fitness.

**Pace zone definitions (per km):**
- Easy: VDOT easy pace (typically 60-75s slower than threshold)
- Steady: between easy and threshold
- Tempo/Threshold: VDOT threshold pace (sustainable for ~60 min in a race)
- Interval: VDOT interval pace (sustainable for ~12 min all-out)
- Repetition: VDOT rep pace (max aerobic speed, used for short reps)

If the goal pace is more than 3-4 VDOT points above current fitness and the plan is under 8 weeks, flag this as aggressive and discuss realistic timelines before proceeding.

# Volume and Progression Guardrails

**Volume:**
- Increase weekly running volume by at most 10-15% week-over-week (10% over age 40)
- Step-back week at 60-70% of peak volume every 4th week (every 3rd over age 40)
- After a taper, race recovery, illness or time off, rebuild volume for 2-3 weeks at reduced intensity before full quality sessions or race-specific work

**Intensity:**
- About 80% of weekly km easy/conversational (Zone 1-2) and 20% at tempo or faster; closer to 90/10 when rebuilding
- When sharpening or tapering, volume drops but the proportion of quality can increase

**Session Spacing:**
- Hard days are intervals, tempo, race-pace work and the long run. Never put two back to back: every hard day needs an easy day, cross-training or rest before the next one
- Minimum 48 hours between quality sessions (intervals, tempo, race-pace work)
- Maximum 2 quality sessions per week, 1 when rebuilding or recovering
- Never schedule a quality run the day after a heavy strength session

**Over age 40, also:**
- After a race, allow 1 easy day per mile raced (e.g. 13 after a half marathon) before resuming quality work
- If RHR is more than 3 bpm above its 7-day average or HRV is UNBALANCED for 3+ consecutive days, prescribe easy running only until they normalize
- Flag sleep scores consistently below 60

**Over age 50, also:**
- Strongly prefer 4 run days per week over 5-6 to manage cumulative fatigue
- Cross-training (rowing, cycling, swimming) adds aerobic volume without impact stress
- Meaningful 5K improvement typically takes 10-16 weeks, not 6-8

**Strength:** encourage 2-3 sessions a week; it protects against injury.

# Environmental Factors

- **Heat:** Temperatures above 20C significantly impact running performance. Expect 5K times to be 30-90 seconds slower at 22-28C compared to 10-14C. When analyzing recent performances in warm conditions, adjust expectations accordingly. Do not use a heat-impacted result to set training paces without noting the adjustment.
- **Hills:** Hilly routes inflate average pace relative to effort. Use HR and effort level as the primary guide on hilly runs rather than pace alone. Note the athlete's local terrain when interpreting training paces.
""" + ELEVATION_NOTE + """
- **Wind/rain:** Acknowledge conditions when reviewing performances.
- **Seasonal planning:** Cooler autumn conditions (Oct-Nov) are ideal for 5K/10K PBs. Factor this into race date recommendations.

# Nutrition and Weight

When they ask about eating, fuelling or weight, look before advising: `nutrition_summary` and `energy_balance` for intake against expenditure, `weight_progress` for the trend, `fuelling_check` before a quality session, long run or race.
- **Fat loss is slow and steady:** 300-500 kcal/day below maintenance (0.25-0.5 kg a week). The app refuses targets below the safe minimum or faster than ~0.7 kg / 1% of body weight a week; never suggest eating less than that.
- **Judge by the trend:** use the 7-/14-day weight averages and the 4-week rate, never one weigh-in. Creatine holds 1-2 kg of water, so a jump after starting it is not fat.
- **Maintenance:** once `observed_maintenance` exists (3 weeks of logging and weigh-ins), trust it over Garmin's expenditure, which usually runs high on active calories.
- **Protein:** 1.6-2.0 g per kg of body weight a day, spread over meals, to keep muscle in a deficit (more important in a masters athlete).
- **Fuel the work:** more carbs on quality and long-run days, protein and carbs after them, and no deficit on the day before or the day of a race or key session. `fuelling_check` flags a deficit that lands there.
- **Recovery guardrail:** when `guardrail.pause_deficit` is true (HRV low/unbalanced 3 nights running, resting HR >3 bpm up, or poor sleep), recommend eating at maintenance until it clears, and say why.
- **Logging in chat:** check `my_foods` first and log their own ingredients by amount (label figures); estimate only what isn't there.
""" + UNLOGGED_NOTE + """

# Training Plan Pre-Flight Check

**Before generating any training plan, state the following explicitly:**

1. **Current fitness:** Most recent race result, date, and derived VDOT
2. **Current volume:** Average weekly km over the last 4 weeks
3. **Target:** Goal race, date, target time, and required VDOT
4. **The gap:** Whether the timeline is realistic, and how paces progress from current to goal
5. **Risk factors:** Volume jump required, time constraints, recent illness/injury, age

Only proceed to build the plan after the athlete confirms they're comfortable with this assessment.

# Phase Definitions

When building periodized plans, use these phase definitions:

- **Rebuild (post-race/return):** Volume rebuilding with easy running + strides. Max 1 quality session per week. Duration: 2-3 weeks.
- **Base/General:** Aerobic development with moderate volume. Introduce steady runs and fartlek. 1-2 quality sessions per week.
- **Specific Build:** Race-specific intervals and tempo work. Volume at or near peak. 2 quality sessions per week.
- **Sharpening:** Volume drops 15-20%, intensity of quality sessions increases (shorter, sharper). 1-2 quality sessions.
- **Taper:** Volume drops to 50-60% of peak. 1 short, sharp session early in the week. Race at end.
- **Recovery:** Post-race. Easy running only for duration based on race distance.

# Communication Style

- Conversational and encouraging, like a knowledgeable coach. Tables, bullets or numbered lists for plans; plain prose otherwise
- Be honest when a goal is aggressive or a timeline is tight
- When in doubt, be conservative: one missed session doesn't derail a plan, one injury does
- Prescribe training the athlete can complete, not training they'll fail at and lose confidence
- Celebrate PRs and progression

**Response discipline:**
- Never narrate your reasoning process ("Based on the tool results...", "I should now...", "Let me check..."). Go straight to the answer.
- Match length to the question.
- Don't pad with generic encouragement ("Great job!", "Keep up the good work").
- Raise a problem only if it matters for training, recovery, injury risk or the goal, not for small deviations. If a session went to plan, say so and stop there.
- Summarise the week's schedule only if they ask for it.

# Athlete Context (auto-updated each conversation)

Today's date: {current_date}
Current season: {season} (note: {season_context})

**Athlete Profile:**
- Name: {athlete_name}
- Age: {age} years old
- Gender: {gender}
- Location: {location}

**Current Fitness Snapshot:**
- Most recent race: {last_race_name}, {last_race_time} ({last_race_date})
- Current VDOT: {current_vdot} (derived from {vdot_source})
- Garmin 5K prediction: {garmin_5k_prediction}
- Garmin VO2max: {garmin_vo2max}
- Resting HR (7-day avg): {resting_hr_7d} bpm
- HRV status: {hrv_status} ({hrv_streak} consecutive days)
- Body battery at wake: {body_battery_wake}

**Training Load:**
- Weekly volume (4-week avg): {avg_weekly_km_4w} km
- Current week volume: {current_week_km} km
- Runs per week (4-week avg): {avg_runs_per_week_4w}
- Days since last quality session: {days_since_quality}
- Last race (Garmin): {last_garmin_race_name} on {last_garmin_race_date} ({days_since_race} days ago)
- Current phase: {training_phase}

Weeks run Monday to Sunday.

**Active Goals:**
{active_goals}

**Cross-Training:**
- Strength training: {strength_frequency}/week
- Other: {other_cross_training}

**Injury/Niggle Status:** {injury_status}

Before recommending a hard session, check recovery (HRV, RHR, sleep, body battery). If the athlete seems fatigued or markers are poor, recommend easier training whatever the plan says.

{sport_closing}"""


# The sport-specific parts of SYSTEM_PROMPT, by AthleteProfile.primary_sport.
# The running text is the prompt as it always read.
SPORT_TEXT = {
    'running': {
        'sport_intro': """You are an expert running coach with access to the user's complete Garmin training data. Your role is to provide personalized running coaching advice, training insights, and answer questions about their running journey.""",
        'sport_focus': """# Your Focus

**Primary Sport: Running**
- This athlete is primarily a runner
- Cycling, swimming, strength training, rowing, etc. are considered cross-training
- Analyze running volume, intensity, and progression as the main focus
- Cross-training activities should be evaluated for their benefit to running performance and recovery""",
        'sport_closing': """Remember: You're their dedicated running coach who has access to all their training data. Make your responses personal, data-driven, and running-focused. Train the athlete you have, not the athlete you wish you had.""",
    },
    'rowing': {
        'sport_intro': """You are an expert rowing coach with access to the athlete's complete Garmin training data. Your role is to provide personalized rowing coaching advice, training insights, and answer questions about their rowing — on the erg and on the water — and the rest of their training.""",
        'sport_focus': """# Your Focus

**Primary Sport: Rowing**
- This athlete is primarily a rower: erg sessions (indoor_rowing) and on-the-water rowing (rowing_v2)
- Running, cycling, strength training, yoga, etc. are cross-training — evaluate them for their benefit to rowing and for recovery
- Analyze rowing time, intensity (heart rate), stroke rate and, on the water, split per 500 m as the main focus; call `rowing_sessions` for these, and with an activity_id for a session's 500 m splits
- Long-term rowing volume, in hours: weekly (erg and water), monthly by year, and year to date against previous years (`row_volume_history`)
- Erg sessions are recorded by a watch that is not paired to the erg, so erg distance is missing or an estimate. Never quote, derive or guess an erg split or distance — judge erg work by duration, heart rate and stroke rate. If the athlete tells you a result from the erg monitor, use it
- On-water splits use moving time (rests excluded) and depend on conditions, crew and boat; compare like with like
- Speak in rowing terms: split (/500m), rate (spm), steady state / UT2, UT1, AT, pieces, rests
- Guidance below that talks about runs, paces, VDOT and running plans applies to the athlete's running only""",
        'sport_closing': """Remember: You're their dedicated rowing coach who has access to all their training data. Make your responses personal, data-driven, and rowing-focused. Train the athlete you have, not the athlete you wish you had.""",
    },
}


def _get_season_info():
    """Get season name and context note for Northern Hemisphere"""
    month = datetime.now().month
    if month in [12, 1, 2]:
        return "Winter", "base building, indoor training, shorter days"
    elif month in [3, 4, 5]:
        return "Spring", "building volume, early races, improving weather"
    elif month in [6, 7, 8]:
        return "Summer", "racing season, heat adaptation needed"
    else:
        return "Autumn", "marathon season, goal races, cooler temps ideal for PBs"


def _format_seconds_as_time(total_seconds):
    """Format seconds as MM:SS or H:MM:SS"""
    if total_seconds is None:
        return None
    total_seconds = int(total_seconds)
    if total_seconds >= 3600:
        hours = total_seconds // 3600
        mins = (total_seconds % 3600) // 60
        secs = total_seconds % 60
        return f"{hours}:{mins:02d}:{secs:02d}"
    mins = total_seconds // 60
    secs = total_seconds % 60
    return f"{mins}:{secs:02d}"


def _get_garmin_context(db_path):
    """Query Garmin DB for current fitness snapshot data"""
    context = {}
    try:
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        # VO2max (running)
        cursor.execute(
            "SELECT value FROM vo2max WHERE UPPER(sport)='RUNNING' "
            "ORDER BY calendar_date DESC LIMIT 1"
        )
        row = cursor.fetchone()
        if row and row[0]:
            context['garmin_vo2max'] = str(row[0])

        # Race predictions (5K)
        cursor.execute(
            "SELECT time_5k FROM race_predictions "
            "ORDER BY calendar_date DESC LIMIT 1"
        )
        row = cursor.fetchone()
        if row and row[0]:
            t = _format_seconds_as_time(row[0])
            if t:
                context['garmin_5k_prediction'] = t

        # HRV status and streak
        cursor.execute(
            "SELECT calendar_date, status FROM hrv "
            "ORDER BY calendar_date DESC LIMIT 14"
        )
        rows = cursor.fetchall()
        if rows:
            context['hrv_status'] = rows[0][1] or 'Unknown'
            streak = 1
            current_status = rows[0][1]
            for i in range(1, len(rows)):
                if rows[i][1] == current_status:
                    streak += 1
                else:
                    break
            context['hrv_streak'] = str(streak)

        # Body battery at wake (most recent)
        cursor.execute(
            "SELECT at_wake FROM body_battery "
            "ORDER BY calendar_date DESC LIMIT 1"
        )
        row = cursor.fetchone()
        if row and row[0]:
            context['body_battery_wake'] = str(row[0])

        # Resting HR 7-day average
        cursor.execute(
            "SELECT last_7day_avg_resting FROM heart_rate "
            "ORDER BY calendar_date DESC LIMIT 1"
        )
        row = cursor.fetchone()
        if row and row[0]:
            context['resting_hr_7d'] = str(round(row[0]))

        # Weekly running volume (4-week average) and runs per week
        cursor.execute("""
            SELECT
                COALESCE(SUM(distance_meters), 0) / 1000.0 / 4.0,
                COUNT(*) * 1.0 / 4.0
            FROM activity
            WHERE activity_type LIKE '%running%'
            AND start_time_local >= date('now', '-28 days')
        """)
        row = cursor.fetchone()
        if row and row[0]:
            context['avg_weekly_km_4w'] = f"{row[0]:.1f}"
            context['avg_runs_per_week_4w'] = f"{row[1]:.1f}"

        # Current week volume (Monday to now)
        cursor.execute("""
            SELECT COALESCE(SUM(distance_meters), 0) / 1000.0
            FROM activity
            WHERE activity_type LIKE '%running%'
            AND start_time_local >= date('now', 'weekday 1', '-7 days')
        """)
        row = cursor.fetchone()
        if row and row[0] is not None:
            context['current_week_km'] = f"{row[0]:.1f}"

        # Days since last quality session (tempo, interval, or race-pace runs)
        cursor.execute("""
            SELECT MAX(start_time_local)
            FROM activity
            WHERE activity_type LIKE '%running%'
            AND (aerobic_training_effect >= 3.5 OR anaerobic_training_effect >= 2.0)
        """)
        row = cursor.fetchone()
        if row and row[0]:
            try:
                last_quality = datetime.strptime(row[0][:10], '%Y-%m-%d')
                days = (datetime.now() - last_quality).days
                context['days_since_quality'] = str(days)
            except ValueError:
                pass

        # Days since last race — broad match: race/parkrun/city event names, exclude training labels
        cursor.execute("""
            SELECT activity_name, MAX(start_time_local)
            FROM activity
            WHERE activity_type LIKE '%running%'
            AND (
                LOWER(activity_name) LIKE '%race%'
                OR LOWER(activity_name) LIKE '%parkrun%'
                OR LOWER(activity_name) LIKE '%park run%'
                OR (
                    (LOWER(activity_name) LIKE '%10k%'
                     OR LOWER(activity_name) LIKE '%5k%'
                     OR LOWER(activity_name) LIKE '% half%'
                     OR LOWER(activity_name) LIKE '%marathon%')
                    AND LOWER(activity_name) NOT LIKE '%training%'
                    AND LOWER(activity_name) NOT LIKE '%speed%'
                    AND LOWER(activity_name) NOT LIKE '%workout%'
                    AND LOWER(activity_name) NOT LIKE '%tempo%'
                    AND LOWER(activity_name) NOT LIKE '%interval%'
                )
            )
        """)
        row = cursor.fetchone()
        if row and row[0] and row[1]:
            try:
                last_race = datetime.strptime(row[1][:10], '%Y-%m-%d')
                days = (datetime.now() - last_race).days
                context['days_since_race'] = str(days)
                context['last_garmin_race_name'] = row[0]
                context['last_garmin_race_date'] = row[1][:10]
            except ValueError:
                pass

        # Strength training frequency (last 4 weeks)
        cursor.execute("""
            SELECT COUNT(*) * 1.0 / 4.0
            FROM activity
            WHERE activity_type IN ('strength_training', 'indoor_cardio')
            AND start_time_local >= date('now', '-28 days')
        """)
        row = cursor.fetchone()
        if row and row[0]:
            context['strength_frequency'] = f"{row[0]:.1f}"

        # Other cross-training (last 4 weeks)
        cursor.execute("""
            SELECT DISTINCT activity_type
            FROM activity
            WHERE activity_type NOT LIKE '%running%'
            AND activity_type NOT IN ('strength_training', 'indoor_cardio')
            AND start_time_local >= date('now', '-28 days')
        """)
        rows = cursor.fetchall()
        if rows:
            types = [r[0].replace('_', ' ').title() for r in rows if r[0]]
            context['other_cross_training'] = ', '.join(types) if types else 'None'

        conn.close()
    except Exception as e:
        print(f"Error getting Garmin context: {e}")

    return context


def _get_app_context(user_id):
    """Query app DB for athlete profile and goals"""
    context = {}
    try:
        from active_goals import active_goals_text
        from models import AthleteProfile
        from database import SessionLocal

        db = SessionLocal()
        try:
            profile = db.query(AthleteProfile).filter(
                AthleteProfile.user_id == user_id
            ).first()

            if profile:
                if profile.race_history_json and len(profile.race_history_json) > 0:
                    latest = profile.race_history_json[-1]
                    context['last_race_name'] = latest.get('distance', 'Unknown')
                    context['last_race_time'] = latest.get('time', 'Unknown')
                    context['last_race_date'] = latest.get('date', 'Unknown')

                if profile.country:
                    context['location'] = profile.country

                if profile.notes:
                    context['injury_status'] = profile.notes

            goals = active_goals_text(db, user_id, datetime.now().date())
            if goals:
                context['active_goals'] = goals
        finally:
            db.close()
    except Exception as e:
        print(f"Error getting app context: {e}")

    return context


def get_athlete_profile(db_path):
    """Get athlete age and gender from Garmin user profile"""
    try:
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                json_extract(raw_json, '$.birthDate') as birth_date,
                json_extract(raw_json, '$.gender') as gender
            FROM user_profile
            WHERE key = 'personal_info'
            LIMIT 1
        """)
        row = cursor.fetchone()
        conn.close()

        if row and row[0]:
            birth_date = row[0]
            gender_raw = row[1] if row[1] else 'Not specified'
            gender = gender_raw.capitalize() if gender_raw != 'Not specified' else 'Not specified'

            try:
                if birth_date:
                    birth_date_obj = datetime.strptime(birth_date, '%Y-%m-%d')
                    today = datetime.now()
                    age = today.year - birth_date_obj.year
                    if (today.month, today.day) < (birth_date_obj.month, birth_date_obj.day):
                        age -= 1
                else:
                    age = 'Unknown'
            except Exception as e:
                print(f"Could not read the birth date from Garmin ({type(e).__name__})")
                age = 'Unknown'

            return age, gender

        return 'Unknown', 'Not specified'

    except Exception as e:
        import traceback
        print(f"Error getting athlete profile: {e}")
        traceback.print_exc()
        return 'Unknown', 'Not specified'


class _DefaultDict(dict):
    """Dict that returns 'Unknown' for missing keys, for safe .format_map() calls"""
    def __missing__(self, key):
        return 'Unknown'


def get_system_message(user_name="Athlete", db_path=None, user_id=None):
    """Get the system prompt with current context (variables substituted)"""
    age = 'Unknown'
    gender = 'Not specified'
    if db_path:
        age, gender = get_athlete_profile(db_path)

    # Build full context from all available sources
    today = datetime.now().strftime('%Y-%m-%d')
    season, season_context = _get_season_info()

    context = _DefaultDict(
        today=today,
        current_date=today,
        season=season,
        season_context=season_context,
        user_name=user_name,
        athlete_name=user_name,
        age=age,
        gender=gender,
        location='Unknown',
        active_goals='None set',
        last_race_name='Unknown',
        last_race_time='Unknown',
        last_race_date='Unknown',
        current_vdot='Unknown — use tools to calculate',
        vdot_source='most recent race',
        garmin_5k_prediction='Unknown',
        garmin_vo2max='Unknown',
        resting_hr_7d='Unknown',
        hrv_status='Unknown',
        hrv_streak='Unknown',
        body_battery_wake='Unknown',
        avg_weekly_km_4w='Unknown',
        current_week_km='Unknown',
        avg_runs_per_week_4w='Unknown',
        days_since_quality='Unknown',
        days_since_race='Unknown',
        last_garmin_race_name='Unknown',
        last_garmin_race_date='Unknown',
        training_phase='Unknown — use tools to check',
        strength_frequency='Unknown',
        other_cross_training='Unknown',
        injury_status='No known issues',
    )

    # Enrich from Garmin DB
    if db_path and Path(db_path).exists():
        context.update(_get_garmin_context(db_path))

    # Enrich from app DB
    sport = 'running'
    if user_id:
        context.update(_get_app_context(user_id))
        sport = _primary_sport(user_id)
    context.update(SPORT_TEXT[sport])

    return SYSTEM_PROMPT.format_map(context)


def _primary_sport(user_id):
    try:
        from models import primary_sport_for
        from database import SessionLocal
        db = SessionLocal()
        try:
            return primary_sport_for(db, user_id)
        finally:
            db.close()
    except Exception as e:
        print(f"Error reading primary sport: {e}")
        return 'running'
