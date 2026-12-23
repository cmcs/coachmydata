# Activity Coaching Report Feature

## Problem Statement

As a user, I want to select a specific activity and get a detailed coaching report that:
- Highlights what went well
- Identifies areas for improvement
- Flags critical judgment errors (e.g., started too fast, ignored HR zones)
- Analyzes physiological indicators (HR, pace, cadence, L/R balance, etc.)

## Architecture Requirements

1. **Pre-extracted data**: Extract relevant activity data to the filesystem once, under the user's data folder. AI analysis consumes this data — no re-extraction per analysis request.

2. **Structured for flexibility**: The extracted data should be detailed and structured to support various coaching questions, not just a single report format.

3. **MCP-ready**: Support MCP interrogation from the start — both for initial report generation and follow-up questions in chatbot.

## Decisions Made

| Decision | Choice |
|----------|--------|
| Extraction trigger | On-demand (when user requests analysis) |
| MCP timing | MCP tool from start (not REST-first) |
| UI entry point | Both: activity list click AND chatbot command |
| Key metrics | Pacing/splits, HR zones, Running dynamics (not power) |

---

## Data Requirements

### Source: garmin.db (per-user Garmin database)

**Activity table** — core metrics:
- `activity_id`, `activity_name`, `activity_type`, `start_time_local`
- `distance_meters`, `duration_seconds`, `moving_duration_seconds`
- `average_hr`, `max_hr`, `average_speed`, `max_speed`
- `avg_cadence`, `max_cadence`
- `aerobic_training_effect`, `anaerobic_training_effect`
- `elevation_gain`, `elevation_loss`
- `location_name`, `min_temperature`, `max_temperature`

**Activity splits** (`activity_splits` table):
- Per-lap: `split_number`, `distance_meters`, `duration_seconds`
- Per-lap: `average_hr`, `max_hr`, `avg_cadence`, `average_speed`

**HR zones** (`activity_hr_zones` table):
- Time in zones 1-5 (seconds)

**Running dynamics** (`running_dynamics` table):
- `avg_gct` (ground contact time ms)
- `avg_gct_balance` (L/R balance %)
- `avg_vert_osc` (vertical oscillation cm)
- `avg_vert_ratio` (vertical ratio %)
- `avg_stride_len` (stride length m)

**Weather** (`activity_weather` table):
- Temperature, humidity, wind conditions

**Trackpoints** (`activity_trackpoints` table):
- GPS coordinates, altitude, speed, HR, cadence per point
- Use for pace/HR drift analysis (sample every 30s or ~100 points max)

### Source: app.db (application database)

**Athlete profile** (`athlete_profiles` table):
- Age, weight, gender
- HR zones: `resting_hr`, `max_hr`, `z2_hr_ceiling`, `lt_hr_low/high`
- Pace zones: `easy_pace`, `tempo_pace`, `interval_pace`, `race_5k_pace`
- Race history: recent race results for context

**Current goal** (`goals` table):
- `race_distance`, `race_date`, `target_time_seconds`
- e.g., "Sub-25 5K on October 15"

**Training plan** (`training_plans` table):
- `start_date`, `end_date`, `total_weeks`, `phase_type`
- Links to goal via `goal_id`

**Planned workout** (`training_workouts` table):
- `week_number`, `day_of_week`, `workout_type`
- `description`, `distance_km`, `target_pace`, `intervals`
- `actual_activity_id` — links completed workout to Garmin activity

### Activity Intent Detection

To determine if an activity was a planned workout, race, or ad-hoc run:

1. **Check `actual_activity_id`**: If a `TrainingWorkout` row has this activity's ID, it was a planned workout
2. **Match by date**: Find workouts scheduled for the activity's date
3. **Infer from activity name**: "Parkrun", "Race", "5K" etc. suggest race effort
4. **Fall back to ad-hoc**: If no match, treat as unplanned run

---

## Extracted Data Structure

Output file: `data/garmin/<email>/analysis/<activity_id>.json`

```json
{
  "activity_id": 12345678,
  "extracted_at": "2024-09-06T10:30:00Z",
  
  "summary": {
    "name": "Morning Run",
    "type": "running",
    "date": "2024-09-05",
    "start_time": "07:15:00",
    "distance_km": 8.2,
    "duration_minutes": 45.5,
    "moving_duration_minutes": 44.2,
    "avg_pace": "5:32/km",
    "avg_hr": 148,
    "max_hr": 165,
    "avg_cadence": 172,
    "elevation_gain_m": 85,
    "aerobic_te": 3.2,
    "anaerobic_te": 0.8,
    "location": "Richmond Park, London",
    "temperature_c": 14
  },
  
  "splits": [
    {"km": 1, "pace": "5:45", "hr": 142, "cadence": 170, "elevation": 12},
    {"km": 2, "pace": "5:38", "hr": 146, "cadence": 171, "elevation": -5},
    // ...
  ],
  
  "hr_zones": {
    "zone1_seconds": 120,
    "zone2_seconds": 1800,
    "zone3_seconds": 600,
    "zone4_seconds": 180,
    "zone5_seconds": 0,
    "zone_distribution_pct": [4, 66, 22, 7, 0]
  },
  
  "running_dynamics": {
    "avg_ground_contact_ms": 245,
    "ground_contact_balance_pct": 50.2,
    "avg_vertical_oscillation_cm": 8.5,
    "avg_vertical_ratio_pct": 7.8,
    "avg_stride_length_m": 1.12
  },
  
  "pace_hr_drift": {
    "first_half_pace": "5:28",
    "second_half_pace": "5:36",
    "first_half_hr": 145,
    "second_half_hr": 152,
    "drift_pct": 4.8
  },
  
  "trackpoints_sampled": [
    {"elapsed_min": 0, "pace": "5:50", "hr": 135, "cadence": 168},
    {"elapsed_min": 5, "pace": "5:35", "hr": 144, "cadence": 171},
    // ~100 points max
  ],
  
  "weather": {
    "temperature_c": 14,
    "humidity_pct": 78,
    "wind_speed_kmh": 12,
    "conditions": "Partly cloudy"
  }
}
```

---

## Coaching Context (injected at analysis time)

Not persisted in the JSON — fetched fresh when generating report:

```json
{
  "athlete": {
    "age": 35,
    "max_hr": 188,
    "z2_ceiling": 150,
    "easy_pace": "5:50-6:20/km",
    "tempo_pace": "5:10-5:25/km",
    "race_5k_pace": "5:00/km"
  },
  
  "current_goal": {
    "race": "5K",
    "target_time": "24:59",
    "race_date": "2024-10-15",
    "weeks_until_race": 6
  },
  
  "activity_intent": {
    "source": "training_plan",
    "planned_workout": {
      "type": "easy",
      "description": "Easy 8km at conversational pace",
      "target_pace": "5:50-6:20/km",
      "target_hr": "Z2 (< 150 bpm)"
    }
  },
  
  "training_context": {
    "plan_week": 4,
    "plan_phase": "base building",
    "weekly_volume_so_far_km": 22,
    "weekly_target_km": 35
  }
}
```

---

## Coaching Analysis Requirements

### Report Sections

1. **Summary** (2-3 sentences)
   - What kind of run was this? Did it achieve its purpose?

2. **What Went Well** (bullet points)
   - Metrics that were on target or better
   - Good execution relative to intent

3. **Areas for Improvement** (bullet points)
   - Specific, actionable feedback
   - Reference target zones/paces from athlete profile

4. **Critical Errors** (if any)
   - Judgment mistakes: started too fast, ignored HR ceiling, wrong intensity for workout type
   - Only flag genuine errors, not minor deviations

5. **Metric Analysis**
   - **Pacing**: Split consistency, positive/negative split, pace vs. plan
   - **HR Response**: Time in zones vs. expected, cardiac drift, HR vs. pace decoupling
   - **Running Dynamics**: Cadence, ground contact, balance anomalies

### Coaching Judgment Examples

| Scenario | Good | Bad |
|----------|------|-----|
| Easy run HR | Stayed in Z2 (< 150) | Avg HR 160, too hard |
| Tempo pacing | Even splits within 5 sec | First km 20 sec faster than last |
| Long run | Negative split, controlled HR drift | Started at race pace, blew up |
| Intervals | Hit target pace on work segments | Ran recoveries too fast |

---

## MCP Tool Specification

### `activity_coaching_report`

**Description**: Generate a coaching analysis for a specific activity, considering the athlete's profile, current goal, and training plan context.

**Input**:
```json
{
  "activity_id": {
    "type": "integer",
    "required": true,
    "description": "Garmin activity ID"
  },
  "focus": {
    "type": "string",
    "enum": ["all", "pacing", "hr", "dynamics"],
    "default": "all",
    "description": "Which aspect to emphasize"
  }
}
```

**Output**:
```json
{
  "summary": "string",
  "went_well": ["string"],
  "improvements": ["string"],
  "critical_errors": ["string"],
  "metric_analysis": {
    "pacing": "string",
    "hr_zones": "string", 
    "dynamics": "string"
  },
  "activity_intent": "string",
  "extracted_data_path": "string"
}
```

---

## Frontend Requirements

### Activity List Enhancement (`ActivitiesView.jsx`)
- Make rows clickable → navigate to `/activity/:id`
- Visual indicator that analysis is available

### New Activity Detail View (`ActivityDetailView.jsx`)
- **Header**: Activity name, date, distance, duration, map thumbnail (future)
- **Coaching Report Panel**: 
  - Summary
  - Went well / Improvements / Critical errors (collapsible)
  - Metric deep-dives with simple visualizations
- **Loading state**: Show while report generates (LLM call)
- **Error state**: Handle missing data gracefully

### Chatbot Integration
- No frontend changes needed — chatbot already has MCP access
- User can say "analyze my run from Tuesday" or "what went wrong in my tempo run"

---

## Success Criteria

1. User can select an activity and see a coaching analysis
2. Analysis is based on pre-extracted data (not re-queried from Garmin each time)
3. Follow-up questions possible via chatbot (MCP interrogation)
4. No AI required for data extraction step
5. Analysis understands:
   - Current fitness level (athlete profile)
   - Current training plan and weekly context
   - Primary training goal
   - Activity intent (planned workout type, race, or ad-hoc)

---

## Out of Scope (for now)

- Map visualization of route
- Comparison to previous similar activities
- Segment analysis (Strava-style)
- Power-based metrics (user didn't select)
- Batch analysis of multiple activities
