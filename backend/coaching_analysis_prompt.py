"""
Coaching prompt templates for activity analysis.
Generates structured prompts for LLM-powered coaching insights.
"""
import json


def build_coaching_prompt(activity_data: dict, coaching_context: dict, focus: str = 'all',
                          rowing_session: dict = None, conditions: dict = None) -> str:
    """
    Build a coaching analysis prompt for the LLM.
    Returns a prompt string that instructs the LLM to analyze the activity
    and return structured JSON coaching insights.
    """

    # Format activity summary
    summary = activity_data['summary']
    activity_str = f"""
Activity: {summary['name']} ({summary['type']})
Date: {summary['date']} at {summary['start_time']}
Distance: {summary['distance_km']} km in {summary['duration_minutes']} min (moving: {summary['moving_duration_minutes']} min)
Pace: {summary['avg_pace']} (max {summary['max_pace']})
HR: {summary['average_hr']} avg (max {summary['max_hr']})
Cadence: {summary['avg_cadence']} avg (max {summary['max_cadence']})
Training Effect: Aerobic {summary['aerobic_training_effect']}, Anaerobic {summary['anaerobic_training_effect']}
Location: {summary['location_name']}
"""
    # Terrain climb under the route only: the watch's barometric elevation
    # drifts by hundreds of metres, so with no terrain figure there's no line
    if summary.get('elevation_gain') is not None:
        activity_str += (f"Elevation (terrain under the route): +{summary['elevation_gain']:.0f} m, "
                         f"-{summary['elevation_loss']:.0f} m\n")

    weather = activity_data.get('weather')
    if weather:
        parts = [f"{weather['temperature_c']:.0f}°C"]
        if weather.get('feels_like_c') is not None:
            parts.append(f"feels like {weather['feels_like_c']:.0f}°C")
        if weather.get('humidity_pct') is not None:
            parts.append(f"humidity {weather['humidity_pct']:.0f}%")
        if weather.get('wind_speed_kmh') is not None:
            parts.append(f"wind {weather['wind_speed_kmh']:.0f} km/h")
        if weather.get('precipitation_mm'):
            parts.append(f"rain {weather['precipitation_mm']:.1f} mm in the hour")
        if weather.get('conditions'):
            parts.append(weather['conditions'].lower())
        activity_str += f"Weather (Open-Meteo, {weather['hour']}): {', '.join(parts)}\n"

    # Format splits
    splits_str = ""
    if activity_data['splits']:
        splits_str = "\nPer-km splits:\n"
        for split in activity_data['splits'][:min(15, len(activity_data['splits']))]:
            splits_str += f"  km {split['km']}: {split['pace']} ({split['average_hr']} bpm, {split['avg_cadence']} cad)\n"
        if len(activity_data['splits']) > 15:
            splits_str += f"  ... and {len(activity_data['splits']) - 15} more splits\n"

    # Format minute-by-minute trackpoints for detailed pace analysis
    trackpoints_str = ""
    if activity_data.get('trackpoints_sampled'):
        trackpoints = activity_data['trackpoints_sampled']
        trackpoints_str = "\nPace by Minute (key moments):\n"
        # Show first minute, middle, last minute, and any with significant pace changes
        if len(trackpoints) > 0:
            trackpoints_str += f"  Min 1: {trackpoints[0].get('distance_km', 0)} km, {trackpoints[0]['pace']} at {trackpoints[0]['hr']} bpm\n"

            if len(trackpoints) > 2:
                mid_idx = len(trackpoints) // 2
                trackpoints_str += f"  Mid: {trackpoints[mid_idx].get('distance_km', 0)} km, {trackpoints[mid_idx]['pace']} at {trackpoints[mid_idx]['hr']} bpm\n"

            if len(trackpoints) > 1:
                trackpoints_str += f"  Final: {trackpoints[-1].get('distance_km', 0)} km, {trackpoints[-1]['pace']} at {trackpoints[-1]['hr']} bpm\n"

            # Detect significant pace drops (for "went out too fast" analysis)
            if len(trackpoints) > 1:
                trackpoints_str += "\nFull Minute-by-Minute Data:\n"
                for i, tp in enumerate(trackpoints[:min(len(trackpoints), 30)]):  # Show up to 30 minutes
                    trackpoints_str += f"  Min {tp['elapsed_min']}: {tp['pace']} ({tp['hr']} bpm, {tp.get('distance_km', 0)} km)\n"
                if len(trackpoints) > 30:
                    trackpoints_str += f"  ... ({len(trackpoints) - 30} more minutes)\n"

    # Format HR zones
    hr_zones_str = ""
    if activity_data['hr_zones']:
        zones = activity_data['hr_zones']
        dist = zones.get('zone_distribution_pct', [0, 0, 0, 0, 0])
        hr_zones_str = f"""
HR Zone Distribution:
  Zone 1 (Easy): {dist[0]:.0f}%
  Zone 2 (Aerobic): {dist[1]:.0f}%
  Zone 3 (Tempo): {dist[2]:.0f}%
  Zone 4 (Threshold): {dist[3]:.0f}%
  Zone 5 (VO2max): {dist[4]:.0f}%
"""

    # Format running dynamics
    dynamics_str = ""
    if activity_data['running_dynamics']:
        dyn = activity_data['running_dynamics']
        dynamics_str = f"""
Running Dynamics:
  Ground Contact: {dyn['avg_ground_contact_ms']} ms (L/R balance {dyn['ground_contact_balance_pct']}%)
  Vertical Oscillation: {dyn['avg_vertical_oscillation_cm']} cm (ratio {dyn['avg_vertical_ratio_pct']}%)
  Stride Length: {dyn['avg_stride_length_m']} m
"""

    # Format pace/HR drift
    drift_str = ""
    if activity_data['pace_hr_drift']:
        drift = activity_data['pace_hr_drift']
        drift_str = f"""
Pace/HR Drift:
  First half: {drift['first_half_pace']} at {drift['first_half_hr']} bpm
  Second half: {drift['second_half_pace']} at {drift['second_half_hr']} bpm
  HR drift: {drift['drift_pct']}%
"""

    # Format athlete context
    athlete_str = ""
    if coaching_context['athlete']:
        athlete = coaching_context['athlete']
        athlete_str = "\nAthlete Profile:\n"
        if athlete.get('age'):
            athlete_str += f"  Age: {athlete['age']}\n"
        if athlete.get('max_hr'):
            athlete_str += f"  Max HR: {athlete['max_hr']} bpm\n"
        if athlete.get('z2_ceiling'):
            athlete_str += f"  Z2 Ceiling: {athlete['z2_ceiling']} bpm\n"
        if athlete.get('easy_pace'):
            athlete_str += f"  Easy pace: {athlete['easy_pace']}\n"
        if athlete.get('tempo_pace'):
            athlete_str += f"  Tempo pace: {athlete['tempo_pace']}\n"
        if athlete.get('interval_pace'):
            athlete_str += f"  Interval pace: {athlete['interval_pace']}\n"
        if athlete.get('race_5k_pace'):
            athlete_str += f"  Race 5K pace: {athlete['race_5k_pace']}\n"

    # Format goal context
    goal_str = ""
    if coaching_context.get('goals'):
        goal_str = f"\nActive goals, counted from the day of this activity:\n{coaching_context['goals']}\n"

    # Format activity intent
    intent_str = ""
    if coaching_context['activity_intent']:
        intent = coaching_context['activity_intent']
        if intent['source'] == 'training_plan':
            workout = intent['planned_workout']
            intent_str = f"""
Activity Intent: Planned {workout['type']} workout
  Description: {workout['description']}
  Target pace: {workout['target_pace']}
  Target distance: {workout['distance_km']} km
"""
            if workout.get('intervals'):
                intent_str += f"  Intervals: {json.dumps(workout['intervals'])}\n"
        else:
            intent_str = "\nActivity Intent: Unplanned / ad-hoc run\n"

    # Build focus-specific instruction
    focus_instruction = ""
    if focus == 'pacing':
        focus_instruction = "Focus your analysis primarily on pacing execution and splits."
    elif focus == 'hr':
        focus_instruction = "Focus your analysis primarily on heart rate response and zone management."
    elif focus == 'dynamics':
        focus_instruction = "Focus your analysis primarily on running dynamics and form."
    else:
        focus_instruction = "Provide balanced analysis across pacing, heart rate, and running dynamics."

    # Add temporal context for past activities
    temporal_context = ""
    if goal_str:
        temporal_context = "\nIMPORTANT: Read this activity as part of the training for the goals above. Analyze what happened and what the athlete can learn, NOT as a mistake but as a data point in their training. If this was a race effort, acknowledge its value for fitness data while noting recovery needs."

    rowing_str = _rowing_section(rowing_session) if rowing_session else ""
    weather_str = weather_section(conditions) if conditions else ""
    coach = "an elite rowing coach" if rowing_session else "an elite running coach"

    prompt = f"""You are {coach} analyzing a completed activity.
{rowing_str}
{activity_str}{weather_str}{splits_str}{trackpoints_str}{hr_zones_str}{dynamics_str}{drift_str}{athlete_str}{goal_str}{intent_str}{temporal_context}

{focus_instruction}

Analyze this activity and provide coaching insights. Consider:
1. Did the athlete execute the intended workout correctly?
2. How did actual performance compare to target paces and zones?
3. What do the pacing (including minute by minute), heart rate and running dynamics show about how the session went?
4. What can be learned from this activity for future training?
5. For races: Assess execution, pacing strategy, and effort level. Note: unplanned races are data-gathering opportunities but require adequate recovery.
6. If weather is given: did heat, wind or rain explain slower stretches or a higher HR? Use the headwind figures to judge pace into and out of the wind.

Return your analysis as a JSON object with this exact structure:
{{
  "summary": "2-3 sentence summary of the run and how execution went",
  "went_well": [
    "specific positive observation 1",
    "specific positive observation 2"
  ],
  "improvements": [
    "specific actionable improvement"
  ],
  "critical_errors": [
    "critical judgment error 1 (only if genuine error)",
    "critical judgment error 2 (only if genuine error)"
  ],
  "metric_analysis": {{
    "pacing": "Analysis of pace execution, splits consistency, drift, pacing progression through distance",
    "hr_zones": "Analysis of HR response and zone management",
    "dynamics": "Analysis of running form and dynamics"
  }},
  "activity_intent": "Description of what type of run this was and whether executed as intended"
}}

List an improvement only if it matters for training, recovery, injury risk or the goal, not for small deviations. If the session went to plan, leave the list empty.

Return ONLY valid JSON, no markdown, no explanation."""

    return prompt


def _set_text(s):
    if s.get('reps'):
        return f"{s['reps']} reps" + (f" x {s['kg']:g} kg" if s.get('kg') else "")
    if s.get('seconds'):
        return f"{s['seconds']} s" + (f" with {s['kg']:g} kg" if s.get('kg') else "")
    return "reps not recorded" + (f", {s['kg']:g} kg" if s.get('kg') else "")


def _exercise_lines(exercises):
    return [f"  {e['name']}: {'; '.join(_set_text(s) for s in e['sets'])}"
            + (f" ({e['note']})" if e.get('note') else "") for e in exercises]


def build_strength_prompt(activity_data, coaching_context, session, planned, sport='running'):
    """The report prompt for a strength activity: its sets
    (strength.activity_session), the strength work before it and the plan's
    sessions around it (activity_extractor.planned_around)"""
    summary = activity_data['summary']
    lines = [f"You are an elite {sport} and strength coach analyzing a completed strength session.", "",
             f"Activity: {summary['name']}",
             f"Date: {summary['date']} at {summary['start_time']}",
             f"Recorded time: {summary['duration_minutes']} min",
             f"HR: {summary['average_hr']} avg (max {summary['max_hr']})", "",
             "Sets logged on the watch:"]
    lines += _exercise_lines(session['exercises']) or [
        "  None the watch could identify. Say so; don't guess what was done."]
    if session['same_day']:
        lines += ["", "Other strength work the same day:"]
        for s in session['same_day']:
            lines += _exercise_lines(s['exercises'])
    lines += ["", f"Strength sessions in the {session['days']} days before, newest first:"]
    for s in session['earlier']:
        lines += [f" {s['date']}:"] + _exercise_lines(s['exercises'])
    if not session['earlier']:
        lines.append("  None recorded.")
    lines += ["", "Training plan sessions around it:"]
    lines += [f"  {w['date']}: {w['type']}, {w['description']}"
              + (f", {w['distance_km']:g} km" if w['distance_km'] else "") + f" ({w['status']})"
              for w in planned] or ["  None planned."]
    age = (coaching_context.get('athlete') or {}).get('age')
    if age:
        lines += ["", f"Athlete's age: {age}"]
    if coaching_context.get('goals'):
        lines += ["", f"Active goals, counted from the day of this activity:\n{coaching_context['goals']}"]

    return "\n".join(lines) + f"""

Judge this as strength work that supports the athlete's {sport}. Consider:
1. What was done: exercises, sets, reps and load.
2. How it compares with earlier sessions of the same or similar exercises. If there are none, call it a starting point.
3. What it contributes to the athlete's {sport} and goals.
4. How it sits among the plan sessions around it, and how to build it from here.

A low heart rate, a low training effect or a short recording says nothing about how hard or useful strength work was: never use them to play the session down. The sets above are what was recorded, so don't ask the athlete to log what is already there. How hard it felt is not recorded, so don't guess it. The history can be partial: a missing exercise is not a weakness.

Return your analysis as a JSON object with this exact structure:
{{
  "summary": "2-3 sentence summary of the session: what was lifted and what it is worth",
  "went_well": ["specific positive observation"],
  "improvements": ["specific actionable improvement"],
  "critical_errors": ["critical judgment error (only if genuine error)"],
  "metric_analysis": {{
    "strength": "Analysis of the sets and load, and progress against earlier sessions",
    "hr_zones": "One sentence on heart rate, or an empty string if it adds nothing"
  }},
  "activity_intent": "What type of strength session this was and how it fits the training"
}}

List an improvement only if it matters for training, recovery, injury risk or the goal, not for small deviations. If there is nothing worth changing, leave the list empty.

Return ONLY valid JSON, no markdown, no explanation."""


def weather_section(conditions):
    """Hourly weather over the activity and the wind along the route
    (activity_detail.activity_detail's output), as prompt lines"""
    lines = ["Hourly weather (Open-Meteo, at the start point; * = activity under way):"]
    for h in conditions['weather']['hours']:
        lines.append(
            f"  {'*' if h.get('during') else ' '} {h['label']}: {h['temp_c']}°C (feels {h.get('feels_c')}°C), "
            f"wind {h.get('wind_kmh')} km/h from {h.get('wind_dir')}° (gusts {h.get('gust_kmh')}), "
            f"rain {h.get('precip_mm')} mm, humidity {h.get('humidity')}%, WMO code {h.get('code')}"
        )
    wind = [w for w in (conditions.get('wind') or []) if w is not None]
    if wind:
        into = round(100 * sum(1 for w in wind if w > 0) / len(wind))
        lines.append(f"Wind along the route: strongest headwind {max(max(wind), 0)} km/h, strongest "
                     f"tailwind {max(-min(wind), 0)} km/h; {into}% of the route was into the wind.")
    return "\n".join(lines) + "\n"


def _rowing_section(session):
    """Rowing measures for a rowing activity, ahead of the generic (running-shaped) summary"""
    lines = [
        "",
        f"This is a rowing session ({'erg' if session['kind'] == 'erg' else 'on the water'}). "
        "Judge it by split per 500 m, stroke rate and heart rate; ignore the per-km pace, "
        "per-km splits and cadence lines further down, which are running measures.",
    ]
    if session['kind'] == 'erg':
        lines.append("The watch was not paired to the erg: distance is not measured, so do not "
                     "quote or derive an erg split or distance.")
    lines.append(f"Duration: {session['minutes']} min"
                 + (f" (moving {session['moving_minutes']} min)" if session.get('moving_minutes') else ""))
    if session.get('split'):
        lines.append(f"Average split: {session['split']} /500m")
    if session.get('spm'):
        lines.append(f"Stroke rate: {session['spm']} spm avg, {session.get('max_spm')} max")
    if session.get('strokes'):
        lines.append(f"Strokes: {session['strokes']}")
    laps = session.get('laps') or []
    if laps:
        lines.append("Laps:")
        for lap in laps[:30]:
            parts = [f"lap {lap['lap']}"]
            if lap.get('distance_m'):
                parts.append(f"{lap['distance_m']} m")
            parts.append(f"{lap['seconds']} s")
            if lap.get('split'):
                parts.append(f"{lap['split']}/500m")
            if lap.get('spm'):
                parts.append(f"{lap['spm']} spm")
            if lap.get('stroke_distance_m'):
                parts.append(f"{lap['stroke_distance_m']} m/stroke")
            if lap.get('avg_hr'):
                parts.append(f"{lap['avg_hr']} bpm")
            lines.append("  " + ", ".join(parts))
    return "\n".join(lines) + "\n"
