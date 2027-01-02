"""
Database models for CoachMyData
"""
from sqlalchemy import Column, String, Integer, BigInteger, Float, Boolean, DateTime, Text, ForeignKey, JSON, UniqueConstraint, Index
from sqlalchemy.sql import func
from database import Base
import uuid


def generate_id(prefix):
    """Generate unique ID with prefix"""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class User(Base):
    """User account - for now hardcoded single user, ready for multi-user"""
    __tablename__ = 'users'

    id = Column(String, primary_key=True, default=lambda: generate_id('user'))
    email = Column(String, unique=True, nullable=False)
    name = Column(String)
    created_at = Column(DateTime, server_default=func.now())
    last_login = Column(DateTime)
    # Sees every user's AI usage and Settings → Users. Granted there or with set_admin.py
    is_admin = Column(Boolean, nullable=False, default=False, server_default='0')


class UserSettings(Base):
    """User settings and Garmin credentials"""
    __tablename__ = 'user_settings'

    user_id = Column(String, ForeignKey('users.id'), primary_key=True)
    garmin_email = Column(String, nullable=False)
    garmin_password_encrypted = Column(String)  # Encrypted with Fernet
    # Garmin's personal API key (garmin_key.py), encrypted too, and whether Garmin
    # refused it at the last sync
    garmin_key_encrypted = Column(String)
    garmin_key_refused = Column(Boolean, nullable=False, default=False, server_default='0')
    # When the browser sync last worked: with a key, where the next one starts
    browser_synced_at = Column(DateTime)
    # LEGACY/ADVISORY: still written for backwards compatibility, never read.
    # Resolve via paths.garmin_dir_for(user.email) — this column holds a
    # host-absolute path and is meaningless across dev/prod.
    garmin_data_dir = Column(String, nullable=False)
    sync_enabled = Column(Boolean, default=True)
    sync_schedule = Column(String, default='manual')  # 'manual', 'hourly', 'daily'
    preferences = Column(JSON)  # Additional user preferences
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class AthleteProfile(Base):
    """Per-user physiological profile and preferences"""
    __tablename__ = 'athlete_profiles'

    user_id = Column(String, ForeignKey('users.id'), primary_key=True)
    date_of_birth = Column(String)  # YYYY-MM-DD
    gender = Column(String)  # male/female
    weight_kg = Column(Float)
    height_cm = Column(Float)
    # What the coach and dashboard treat as the main sport; the rest is cross-training
    primary_sport = Column(String, nullable=False, default='running', server_default='running')
    # Cap on optional (strength/mobility) session length, minutes
    optional_session_minutes = Column(Integer, nullable=False, default=25, server_default='25')
    # What optional strength sessions build towards, in the athlete's words ("5 strict chin-ups")
    strength_goal = Column(Text)
    # Where they live, for food estimates and coaching; empty = nothing assumed
    country = Column(Text)

    # HR zones (from Garmin or manual)
    resting_hr = Column(Integer)
    max_hr = Column(Integer)
    z2_hr_ceiling = Column(Integer)  # Easy/aerobic ceiling
    lt_hr_low = Column(Integer)  # Lactate threshold HR range
    lt_hr_high = Column(Integer)

    # Pace zones (derived from race results or manual)
    easy_pace_low = Column(String)  # e.g. "6:10/km"
    easy_pace_high = Column(String)  # e.g. "6:40/km"
    tempo_pace_low = Column(String)
    tempo_pace_high = Column(String)
    interval_pace_low = Column(String)
    interval_pace_high = Column(String)
    race_5k_pace = Column(String)

    # Training preferences
    max_run_days_per_week = Column(Integer, default=4)
    preferred_long_run_day = Column(String, default='saturday')  # saturday/sunday
    availability_json = Column(JSON)  # {"monday": "07:30-08:45", "wednesday": "18:00-19:10", ...}
    equipment_json = Column(JSON)  # cross-training gear, shoes etc.

    # Shoe per run type: {"speed", "long", "general": gear id or null, "since", "filled"} (shoes.py)
    shoes_json = Column(JSON)

    # Key race results for context
    race_history_json = Column(JSON)  # [{"distance": "10K", "time": "47:19", "date": "2026-07-26", "hr": 166, "pace": "4:43/km"}]

    notes = Column(Text)  # anything else the coach should know
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class OptionalSession(Base):
    """A short optional session suggested under the day's workout: strength,
    mobility or cross-training — never part of the plan, never 'missed'"""
    __tablename__ = 'optional_sessions'

    id = Column(String, primary_key=True, default=lambda: generate_id('opt'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    date = Column(String, nullable=False)  # YYYY-MM-DD, the athlete's local day
    kind = Column(String, nullable=False)  # 'strength' | 'mobility' | 'cross_train' | 'none'
    title = Column(String)
    minutes = Column(Integer)
    rationale = Column(Text)
    exercises = Column(JSON)  # [{name, sets, reps|seconds, load_kg, rest_s, garmin_category, garmin_exercise}]
    status = Column(String, nullable=False, default='suggested')  # suggested | done | dismissed | replaced
    activity_id = Column(String)  # the Garmin activity that completed it
    garmin_workout_id = Column(String)  # once sent to the watch
    checked = Column(JSON)  # indices into exercises the athlete ticked off; all ticked = done
    skip_reason = Column(String)  # why 'Not today' (SKIP_REASONS in optional_session.py), or None
    analysis = Column(Text)  # the coach's note once every item was ticked (Gemini free tier)
    created_at = Column(DateTime, server_default=func.now())


class StrengthLog(Base):
    """Strength sets the athlete told the coach about in chat ("just did 2 x 20
    push-ups"), done without the watch or a card to tick (log_strength in
    strength_log.py). Counted in strength_history and the card's "Last time",
    never as a strength session"""
    __tablename__ = 'strength_log'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    date = Column(String, nullable=False)  # YYYY-MM-DD, the athlete's local day
    exercise = Column(String, nullable=False)  # Garmin catalog name when it matches one
    sets = Column(JSON, nullable=False)  # [{reps, kg, seconds}]
    note = Column(Text)
    created_at = Column(DateTime, server_default=func.now())


class ActivityReport(Base):
    """The last coaching report made for an activity in the activity view,
    shown again on reopen so it isn't paid for twice (Regenerate replaces it)"""
    __tablename__ = 'activity_reports'
    __table_args__ = (Index('ix_activity_reports_user_activity', 'user_id', 'activity_id', unique=True),)

    id = Column(String, primary_key=True, default=lambda: generate_id('rep'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    activity_id = Column(String, nullable=False)
    report = Column(JSON, nullable=False)  # summary, went_well, improvements, ...
    model = Column(String)
    created_at = Column(DateTime, server_default=func.now())


PRIMARY_SPORTS = ('running', 'rowing')


def country_for(db, user_id):
    """The athlete's country as they typed it, or None"""
    row = db.query(AthleteProfile.country).filter(AthleteProfile.user_id == user_id).first()
    return (row[0] if row else None) or None


def primary_sport_for(db, user_id):
    """The athlete's primary sport, 'running' when no profile says otherwise"""
    profile = db.query(AthleteProfile).filter(AthleteProfile.user_id == user_id).first()
    sport = profile.primary_sport if profile else None
    return sport if sport in PRIMARY_SPORTS else 'running'


class Goal(Base):
    """Racing goal"""
    __tablename__ = 'goals'

    id = Column(String, primary_key=True, default=lambda: generate_id('goal'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    name = Column(String, nullable=False)  # "Spring Marathon"
    race_distance = Column(String, nullable=False)  # '5k', '10k', 'half', 'marathon'
    race_date = Column(DateTime, nullable=False)
    target_time_seconds = Column(Integer)  # Target finish time (optional)
    notes = Column(Text)  # Additional context
    status = Column(String, default='active')  # 'active', 'achieved', 'missed', 'cancelled'
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class TrainingPlan(Base):
    """Training plan"""
    __tablename__ = 'training_plans'

    id = Column(String, primary_key=True, default=lambda: generate_id('plan'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    goal_id = Column(String, ForeignKey('goals.id'))  # Linked to a goal
    name = Column(String, nullable=False)
    description = Column(Text)  # AI-generated plan description
    race_date = Column(DateTime)
    start_date = Column(DateTime)
    end_date = Column(DateTime)
    total_weeks = Column(Integer)
    phase_type = Column(String)  # "preparatory" or "race-specific"
    rationale = Column(Text)  # Why this plan was chosen
    status = Column(String, default='active')  # 'active', 'replaced', 'ended' (its goal is no longer active), 'completed', 'cancelled'
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class TrainingWorkout(Base):
    """Individual workout in training plan"""
    __tablename__ = 'training_workouts'

    id = Column(String, primary_key=True, default=lambda: generate_id('workout'))
    plan_id = Column(String, ForeignKey('training_plans.id'), nullable=False)
    week_number = Column(Integer, nullable=False)
    day_of_week = Column(Integer, nullable=False)  # 0=Monday, 6=Sunday
    workout_type = Column(String, nullable=False)  # "easy", "tempo", "intervals", "long", "rest"
    description = Column(String, nullable=False)
    distance_km = Column(Float)
    target_pace = Column(String)  # "4:30/km" or "5:00-5:30/km"
    intervals = Column(JSON)  # {"reps": 6, "distance": 800, "pace": "3:20/km", "rest": "90s"}
    # Canonical step list written at generation time — the source of truth for
    # Send to Watch. See garmin_workout.normalize_steps for the schema.
    # {"steps": [{"type": "warmup", "distance_m": 2000, "pace": "6:15-6:45/km"}, ...]}
    structured_steps = Column(JSON)
    notes = Column(Text)
    completed = Column(Boolean, default=False)
    completed_at = Column(DateTime)
    actual_activity_id = Column(String)  # Links to Garmin activity
    workout_feedback = Column(Text)  # AI-generated post-completion feedback
    actual_distance_km = Column(Float)
    actual_avg_pace = Column(String)    # e.g. "5:42/km"
    actual_avg_hr = Column(Integer)
    actual_duration = Column(String)    # e.g. "44:12"
    # A deliberate skip, distinct from a session that simply went unrun. Kept
    # out of auto-matching so a neighbouring day's run can't be attached to it.
    skipped = Column(Boolean, default=False, nullable=False, server_default='0')
    skipped_reason = Column(Text)
    adjustment_note = Column(Text)  # Why the coach moved/changed this session


class PlanAdjustment(Base):
    """One change the athlete agreed to mid-plan: a skip, a reschedule or a rebuild.

    The log is read back by the coach, so a run of fatigue skips is visible as a
    pattern rather than lost in the individual workout rows.
    """
    __tablename__ = 'plan_adjustments'

    id = Column(String, primary_key=True, default=lambda: generate_id('adj'))
    plan_id = Column(String, ForeignKey('training_plans.id'), nullable=False)
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    kind = Column(String, nullable=False)  # 'skip', 'unskip', 'reschedule', 'rebuild'
    reason = Column(Text)
    summary = Column(Text)
    changes = Column(JSON)  # [{"workout_id", "action", "before": {...}, "after": {...}}]
    created_at = Column(DateTime, server_default=func.now())


class FoodEntry(Base):
    """One logged food or supplement. Column names and units follow garmin.db's
    nutrition_food_log (Garmin Connect's food log, a Connect+ feature) so the two
    can be merged with a UNION if Garmin logging is ever used.

    The figures are copied in when logged and never recomputed, so correcting
    an ingredient or a meal later leaves past days as they were. food_id,
    amount and meal_id only record where an entry came from."""
    __tablename__ = 'food_entries'

    id = Column(String, primary_key=True, default=lambda: generate_id('food'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    calendar_date = Column(String, nullable=False, index=True)  # YYYY-MM-DD, the day it was eaten
    logged_at = Column(DateTime, server_default=func.now())
    meal_time = Column(String, nullable=False)  # breakfast | lunch | dinner | snack | supplement
    food_name = Column(String, nullable=False)
    brand_name = Column(String)
    serving_qty = Column(Float)
    serving_unit = Column(String)
    calories = Column(Float)
    protein = Column(Float)  # g
    fat = Column(Float)  # g
    carbs = Column(Float)  # g
    fiber = Column(Float)  # g
    sugar = Column(Float)  # g
    saturated_fat = Column(Float)  # g
    sodium = Column(Float)  # mg
    source = Column(String, nullable=False, default='manual')  # manual | ai_estimate | label
    confidence = Column(Float, nullable=False, default=1.0)  # 0-1; below 1 is an estimate
    group_id = Column(String, index=True)  # items logged together as one meal
    food_id = Column(String)  # the ingredient it was logged from
    amount = Column(Float)  # how much of it, in amount_unit
    amount_unit = Column(String)  # g | ml
    meal_id = Column(String)  # the saved meal it was logged from


class Food(Base):
    """An ingredient in the athlete's library, from its nutrition label, an AI
    estimate or typed in. Nutrients are per 100 g, or per 100 ml for a liquid,
    with named portions ("slice" = 40 g). One with a schedule is a supplement
    checkbox: 'daily' (creatine) or 'key_days' (whey on quality and long days)."""
    __tablename__ = 'foods'

    id = Column(String, primary_key=True, default=lambda: generate_id('fd'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    name = Column(String, nullable=False)
    brand = Column(String)
    barcode = Column(String)
    basis = Column(String, nullable=False, default='g', server_default='g')  # g | ml: nutrients per 100 of these
    density = Column(Float)  # g per ml, so a liquid can be weighed or a solid measured; optional
    calories = Column(Float, nullable=False)
    protein = Column(Float)
    fat = Column(Float)
    carbs = Column(Float)
    fiber = Column(Float)
    sugar = Column(Float)
    saturated_fat = Column(Float)
    sodium = Column(Float)  # mg
    portions = Column(JSON)  # [{"name": "slice", "amount": 40}], amount in basis units
    default_portion = Column(String)  # a portion name, or the basis unit
    source = Column(String, nullable=False, default='manual')  # label | ai_estimate | manual
    confidence = Column(Float, nullable=False, default=1.0)
    schedule = Column(String)  # None | 'daily' | 'key_days'
    archived = Column(Boolean, nullable=False, default=False, server_default='0')
    use_count = Column(Integer, nullable=False, default=0, server_default='0')
    last_used = Column(DateTime)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class Meal(Base):
    """A saved meal for one-tap logging. Its components refer to ingredients
    ({"food_id", "qty", "portion"}), so correcting an ingredient corrects the
    meal; a component with "item" holds an estimated food that isn't in the
    library, with its own figures."""
    __tablename__ = 'meals'

    id = Column(String, primary_key=True, default=lambda: generate_id('meal'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    name = Column(String, nullable=False)
    meal_time = Column(String)
    components = Column(JSON, nullable=False)
    use_count = Column(Integer, nullable=False, default=0, server_default='0')
    last_used = Column(DateTime)
    created_at = Column(DateTime, server_default=func.now())


class NutritionTarget(Base):
    """Daily intake targets from effective_date on. Append-only: the newest
    effective_date on or before a day applies, and the history stays readable."""
    __tablename__ = 'nutrition_targets'

    id = Column(String, primary_key=True, default=lambda: generate_id('ntgt'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    effective_date = Column(String, nullable=False)  # YYYY-MM-DD
    kcal_target = Column(Float)
    protein_g = Column(Float)
    carbs_g = Column(Float)
    fat_g = Column(Float)
    deficit_kcal = Column(Float)
    goal_weight_kg = Column(Float)
    target_rate_kg_per_week = Column(Float)
    set_by = Column(String, nullable=False, default='athlete')  # athlete | coach
    reason = Column(Text)
    created_at = Column(DateTime, server_default=func.now())


class Conversation(Base):
    """Chat conversation"""
    __tablename__ = 'conversations'

    id = Column(String, primary_key=True, default=lambda: generate_id('conv'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    title = Column(String)  # Auto-generated or user-set
    started_at = Column(DateTime, server_default=func.now())
    last_message_at = Column(DateTime)


class Message(Base):
    """Chat message"""
    __tablename__ = 'messages'

    id = Column(String, primary_key=True, default=lambda: generate_id('msg'))
    conversation_id = Column(String, ForeignKey('conversations.id'), nullable=False)
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    role = Column(String, nullable=False)  # 'user', 'assistant', 'system'
    content = Column(Text, nullable=False)
    meta = Column(JSON)  # Tool calls, context, etc. (renamed from 'metadata' - reserved word)
    timestamp = Column(DateTime, server_default=func.now())


class PersonalRecord(Base):
    """Cached personal records from Garmin data"""
    __tablename__ = 'personal_records'

    id = Column(String, primary_key=True, default=lambda: generate_id('pr'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    distance_name = Column(String, nullable=False)  # "5K", "10K", "Half Marathon"
    distance_meters = Column(Integer, nullable=False)
    time_seconds = Column(Integer, nullable=False)
    pace_per_km = Column(String)  # "4:15/km"
    activity_id = Column(String)  # Garmin activity_id
    activity_date = Column(DateTime)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class SyncJob(Base):
    """Track Garmin sync jobs"""
    __tablename__ = 'sync_jobs'

    id = Column(String, primary_key=True, default=lambda: generate_id('sync'))
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    status = Column(String, nullable=False)  # 'pending', 'running', 'success', 'failed'
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    error_message = Column(Text)
    records_synced = Column(Integer)
    progress = Column(Integer, default=0)  # 0-100
    progress_message = Column(String)  # "Syncing activities..."
    # With a Garmin key: its data is in, while the browser gets the rest
    data_ready = Column(Boolean, nullable=False, default=False, server_default='0')
    # The browser part failed though the key's worked: what to tell the athlete
    browser_error = Column(Text)




class AIUsage(Base):
    """One model call: who it was for, which feature made it, its tokens and
    estimated cost, and how it ended (see ai_usage.py)"""
    __tablename__ = 'ai_usage'

    id = Column(String, primary_key=True, default=lambda: generate_id('ai'))
    created_at = Column(DateTime, server_default=func.now(), index=True)
    user_id = Column(String, ForeignKey('users.id'), index=True)  # None if no user was known
    feature = Column(String, nullable=False)  # chat | plan | goal_check | optional_session | food | workout_feedback | activity_report
    via = Column(String)  # the outer feature when nested, e.g. a plan built from the chat
    ref_id = Column(String)  # what it was for or produced: conversation, plan, goal, workout id
    detail = Column(String)  # e.g. chat mode, 'rebuild', 'label'
    provider = Column(String)  # anthropic | gemini
    model = Column(String)
    effort = Column(String)  # low..max as sent (anthropic_client.EFFORT); None = the model's default, or before 22 Dec 2026
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    cache_read_tokens = Column(Integer, default=0)
    cache_write_tokens = Column(Integer, default=0)
    cost_usd = Column(Float, default=0.0)  # estimate from anthropic_client.PRICES
    iterations = Column(Integer, default=0)  # model requests in the tool loop
    duration_ms = Column(Integer)
    outcome = Column(String, nullable=False)  # ok | truncated | refusal | max_iterations | empty | error
    error = Column(Text)


class StarredActivity(Base):
    """An activity the athlete starred. Garmin activities live in garmin.db,
    which belongs to garmin-givemydata, so the star is kept here by id"""
    __tablename__ = 'starred_activities'
    __table_args__ = (UniqueConstraint('user_id', 'activity_id'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    activity_id = Column(BigInteger, nullable=False)  # Garmin activity_id in garmin.db
    starred_at = Column(DateTime, server_default=func.now())


class ActivityWeather(Base):
    """Weather at a GPS activity's start location, for the hour nearest its
    midpoint, from Open-Meteo (weather_enrichment.py). Garmin's own
    activity_weather in garmin.db is the nearest airport station in °F and
    isn't used"""
    __tablename__ = 'activity_weather'
    __table_args__ = (UniqueConstraint('user_id', 'activity_id'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    activity_id = Column(BigInteger, nullable=False)  # Garmin activity_id in garmin.db
    temperature_c = Column(Float)
    apparent_temperature_c = Column(Float)
    humidity_pct = Column(Float)
    wind_speed_kmh = Column(Float)
    wind_direction_deg = Column(Integer)
    precipitation_mm = Column(Float)  # rain in the hour up to observed_at
    weather_code = Column(Integer)  # WMO code
    conditions = Column(String)  # its label, e.g. "Light drizzle"
    observed_at = Column(DateTime)  # the local hour used
    source = Column(String, nullable=False)  # 'historical' | 'forecast' (refetched as historical later); 'archive' = ERA5, pre 22 Nov 2026
    # Every local hour from the one before the start to the one after the end:
    # [{time, temp_c, feels_c, humidity, wind_kmh, wind_dir, gust_kmh, precip_mm, code}].
    # None on rows from before 22 Nov 2026 until the activity is opened
    hours = Column(JSON)
    fetched_at = Column(DateTime, server_default=func.now())


class ActivityElevation(Base):
    """Climb and descent of a GPS activity from the terrain under its route:
    Open-Meteo's elevation API (Copernicus GLO-90) every 50 m along the track
    (terrain_elevation.py). The watch's barometric figures in garmin.db
    (activity.elevation_gain/loss, min/max_elevation, trackpoint altitude_m)
    drift by hundreds of metres and aren't used"""
    __tablename__ = 'activity_elevation'
    __table_args__ = (UniqueConstraint('user_id', 'activity_id'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    activity_id = Column(BigInteger, nullable=False)  # Garmin activity_id in garmin.db
    gain_m = Column(Float)
    loss_m = Column(Float)
    min_m = Column(Float)
    max_m = Column(Float)
    samples = Column(Integer)  # route points looked up
    source = Column(String, nullable=False)  # 'copernicus90'
    fetched_at = Column(DateTime, server_default=func.now())


class ActivityShoes(Base):
    """The shoes Garmin has on a run (shoes.py). `handled`: the app or the
    athlete has set it, so a sync never changes it again"""
    __tablename__ = 'activity_shoes'
    __table_args__ = (UniqueConstraint('user_id', 'activity_id'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey('users.id'), nullable=False, index=True)
    activity_id = Column(BigInteger, nullable=False)  # Garmin activity_id in garmin.db
    shoes = Column(JSON, nullable=False)  # [{"id", "name"}], empty for no shoe
    handled = Column(Boolean, nullable=False, default=False, server_default='0')


class ExerciseGuide(Base):
    """How to do one exercise, by name, for the optional session card's panel
    (exercise_guide.py). Shared by every athlete: it describes the exercise.
    Written once by Gemini's free tier: short cues, one thing to watch for,
    and the closest match in exercise_library.json (free-exercise-db photos,
    else a wger picture), whose images are copied into the data folder"""
    __tablename__ = 'exercise_guides'

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, unique=True)  # as the coach prescribed it
    cues = Column(JSON)  # ["Hang under the rings, arms straight...", ...]
    watch_for = Column(Text)
    library_key = Column(String)  # 'fdb:<id>' | 'wger:<id>', or None: no picture
    variant_note = Column(Text)  # when the picture shows a different variant, e.g. "shown on a bar"
    images = Column(JSON)  # local file names under <DATA_DIR>/exercise_images, once copied
    created_at = Column(DateTime, server_default=func.now())


class Invite(Base):
    """An email an admin has let in (Settings → Users). Google sign-in creates
    an account only for an invited email; the invite is used up then. People
    who already have an account need none"""
    __tablename__ = 'invites'

    email = Column(String, primary_key=True)  # lower case, as the callback compares
    invited_by = Column(String, ForeignKey('users.id'))
    created_at = Column(DateTime, server_default=func.now())


class MCPToken(Base):
    """The athlete's token for Claude Code (mcp_tokens.py), one each. Only its
    SHA-256 is kept"""
    __tablename__ = 'mcp_tokens'

    user_id = Column(String, ForeignKey('users.id'), primary_key=True)
    token_hash = Column(String, nullable=False, unique=True)
    # The site password's fingerprint when it was made; NULL without password sign-in
    password = Column(String)
    created_at = Column(DateTime, nullable=False)  # UTC
    last_used_at = Column(DateTime)  # UTC


class AIKey(Base):
    """An AI provider's key an admin entered in the app (ai_keys.py). One for the
    whole server; a key set in the environment is used instead"""
    __tablename__ = 'ai_keys'

    name = Column(String, primary_key=True)  # 'claude' | 'gemini'
    key_encrypted = Column(String, nullable=False)  # Encrypted with Fernet
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
