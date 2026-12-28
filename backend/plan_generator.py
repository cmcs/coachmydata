"""
AI-powered training plan generator
Claude queries Garmin data via MCP tools, reasons about it, then generates the plan.
"""
import ai_usage
from datetime import datetime, timedelta, date
from models import Goal, TrainingPlan, TrainingWorkout
from database import SessionLocal
from errors import UserError
from llm_client import get_llm_client
from garmin_workout import normalize_steps, steps_distance_m
from mcp_tools import GARMIN_MCP_TOOLS
from mcp_handler import MCPHandler
from pathlib import Path
import json
import logging
import os

log = logging.getLogger(__name__)


def _monday_of_current_week():
    today = datetime.now()
    days_ahead = (7 - today.weekday()) % 7
    return (today + timedelta(days=days_ahead)).replace(hour=0, minute=0, second=0, microsecond=0)


def plan_monday(plan_start):
    """The Monday on or immediately after plan_start — the first Monday of week 1."""
    if isinstance(plan_start, datetime):
        d = plan_start.date()
    elif isinstance(plan_start, date):
        d = plan_start
    else:
        d = datetime.strptime(str(plan_start)[:10], '%Y-%m-%d').date()
    return d + timedelta(days=(7 - d.weekday()) % 7)


def _build_workout(plan_id, workout_data):
    """Turn one generated workout dict into a TrainingWorkout row.

    Steps are normalized here rather than at push time so a malformed list is
    caught while the generation that produced it is still on screen, and so what
    is stored is exactly what will be sent to the watch.
    """
    steps = normalize_steps(workout_data.get('steps'))
    workout_type = workout_data['type']

    if steps is None and workout_type != 'rest':
        log.warning("workout wk%s day%s (%s) has no usable steps — Send to Watch "
                    "will fall back to parsing the description",
                    workout_data.get('week'), workout_data.get('day'), workout_type)
    elif steps:
        # A disagreement here means the prose and the watch will tell the athlete
        # different things. Worth seeing in the log, not worth refusing the plan:
        # time-based steps legitimately contribute no distance.
        planned_m = (workout_data.get('distance_km') or 0) * 1000
        stepped_m = steps_distance_m(steps)
        if planned_m and stepped_m and abs(stepped_m - planned_m) > planned_m * 0.2:
            log.warning("workout wk%s day%s (%s): steps total %.1fkm but "
                        "distance_km says %.1fkm",
                        workout_data.get('week'), workout_data.get('day'),
                        workout_type, stepped_m / 1000, planned_m / 1000)

    return TrainingWorkout(
        plan_id=plan_id,
        week_number=workout_data['week'],
        day_of_week=workout_data['day'],
        workout_type=workout_type,
        description=workout_data['description'],
        distance_km=workout_data.get('distance_km'),
        target_pace=workout_data.get('target_pace'),
        intervals=workout_data.get('intervals'),
        structured_steps={'steps': steps} if steps else None,
        notes=workout_data.get('coaching_tip', workout_data.get('notes'))
    )


# The steps array is what gets sent to the athlete's watch verbatim. The prose
# description stays for the app UI, but it is no longer parsed — see
# garmin_workout.normalize_steps for the accepted schema.
STEPS_PROMPT = """WORKOUT STEPS (this is what gets sent to the watch):

Every workout except "rest" MUST include a "steps" array. The steps are executed
literally by the watch, so they must add up to the workout you described — if the
description says 6 x 800m, the steps say 6 x 800m.

Two kinds of step:

  {"type": "warmup|interval|recovery|cooldown|rest",
   "distance_m": <int>  OR  "duration_s": <int>,   <- exactly one, never both
   "pace": "M:SS-M:SS/km",                          <- omit for no target
   "notes": "short cue shown on the watch"}         <- optional

  {"type": "repeat", "reps": <int>, "steps": [ ...steps to repeat... ]}

Rules:
- Exactly one of distance_m or duration_s on every executable step.
- Recovery between reps goes INSIDE the repeat, after the interval step. A jog
  recovery measured in metres uses distance_m; one measured in time uses duration_s.
  Do not convert one into the other.
- Warm-up and cool-down usually have no pace target — omit "pace" for them.
- Repeats may nest one level, so "3 x (2 x 1km)" is a repeat containing a repeat.
- An easy or long run is a single interval step for the whole distance.

Examples:

  easy 8km:
    "steps": [{"type": "interval", "distance_m": 8000, "pace": "6:15-6:45/km"}]

  6 x 800m with 90s jog, 2km warm-up, 1km cool-down:
    "steps": [
      {"type": "warmup", "distance_m": 2000},
      {"type": "repeat", "reps": 6, "steps": [
        {"type": "interval", "distance_m": 800, "pace": "3:55-4:05/km"},
        {"type": "recovery", "duration_s": 90}
      ]},
      {"type": "cooldown", "distance_m": 1000}
    ]

  20 min tempo with 2km warm-up, 1.5km cool-down:
    "steps": [
      {"type": "warmup", "distance_m": 2000},
      {"type": "interval", "duration_s": 1200, "pace": "4:35-4:45/km"},
      {"type": "cooldown", "distance_m": 1500}
    ]"""


def _requirements_block(goal, instructions=None):
    """The athlete's agreed requirements for the plan: the goal's notes (written
    with the coach) and any instructions the coach passes for this generation.

    They go to the plan writer as binding: without them it fell back on its
    defaults (Tue + Thu quality, a cutback every 3-4 weeks) and missed a
    checkpoint race that was only in the notes (20 Nov 2026)."""
    parts = []
    if goal.notes and goal.notes.strip():
        parts.append(f"  From the goal \"{goal.name}\":\n  {goal.notes.strip()}")
    if instructions and instructions.strip():
        parts.append(f"  Agreed with the athlete for this plan:\n  {instructions.strip()}")
    if not parts:
        return ''
    return ("\n\nATHLETE'S REQUIREMENTS (agreed with the athlete; follow them exactly, and where "
            "they conflict with the COACHING METHODOLOGY defaults below, they win. Races named "
            "here, such as a tune-up race, must appear in the plan on their date):\n"
            + "\n\n".join(parts) + "\n")


class PlanGenerator:
    """Generates training plans — AI discovers data via tools"""

    def __init__(self, user, user_settings):
        self.user = user
        self.settings = user_settings
        self.llm = get_llm_client()
        self.mcp_handler = MCPHandler(user, user_settings)

    def generate_plan(self, goal_id, instructions=None):
        db = SessionLocal()
        try:
            goal = db.query(Goal).filter(Goal.id == goal_id, Goal.user_id == self.user.id).first()
            if not goal:
                raise UserError("Goal not found")

            weeks_available = (goal.race_date - datetime.now()).days // 7

            plan_data = self._generate_with_ai(goal, weeks_available,
                                               instructions=instructions)

            db.query(TrainingPlan).filter(
                TrainingPlan.user_id == self.user.id,
                TrainingPlan.status == 'active'
            ).update({'status': 'replaced'})

            plan = TrainingPlan(
                user_id=self.user.id,
                goal_id=goal.id,
                name=plan_data['name'],
                description=plan_data['description'],
                race_date=goal.race_date,
                start_date=_monday_of_current_week(),
                end_date=goal.race_date,
                total_weeks=plan_data['total_weeks'],
                phase_type=plan_data['phase_type'],
                rationale=plan_data['rationale'],
                status='active'
            )

            db.add(plan)
            db.flush()

            for workout_data in plan_data['workouts']:
                day = workout_data['day']
                if day < 0 or day > 6:
                    continue
                db.add(_build_workout(plan.id, workout_data))

            db.commit()
            db.refresh(plan)
            return plan

        finally:
            db.close()

    def preview_regeneration(self, plan_id, from_date=None):
        """What regenerate_from would keep and replace, without calling the model.

        Lets the caller show the athlete exactly which sessions are at risk
        before spending a generation on it.
        """
        db = SessionLocal()
        try:
            plan, _, split = self._regeneration_split(db, plan_id, from_date)
            return {
                'plan_id': plan.id,
                'plan_name': plan.name,
                'from_week': split['week'],
                'from_day': split['day'],
                'replacing': [
                    {'week': w.week_number, 'day': w.day_of_week,
                     'type': w.workout_type, 'distance_km': w.distance_km}
                    for w in split['stale']
                ],
                'keeping': split['kept'],
                'completed': len(split['completed']),
            }
        finally:
            db.close()

    def _regeneration_split(self, db, plan_id, from_date):
        """Divide a plan's workouts into what survives and what gets rebuilt."""
        plan = db.query(TrainingPlan).filter(
            TrainingPlan.id == plan_id,
            TrainingPlan.user_id == self.user.id
        ).first()
        if not plan:
            raise ValueError("Plan not found")

        goal = db.query(Goal).filter(Goal.id == plan.goal_id).first()
        if not goal:
            raise ValueError("Plan has no goal to regenerate against")

        from_date = from_date or datetime.now().date()
        monday = plan_monday(plan.start_date)
        # The week containing from_date is rebuilt from that day onward;
        # every later week is rebuilt whole.
        days_in = (from_date - monday).days
        current_week = max(1, (days_in // 7) + 1)
        current_dow = from_date.weekday() if days_in >= 0 else 0

        existing = db.query(TrainingWorkout).filter(
            TrainingWorkout.plan_id == plan.id
        ).all()

        def is_future(w):
            if w.week_number > current_week:
                return True
            return w.week_number == current_week and w.day_of_week >= current_dow

        # Never discard a session the athlete has already run, even if it sits
        # in the future — a workout done early is still training history. A
        # deliberate skip is history too: it records why the session didn't happen.
        stale = [w for w in existing if is_future(w) and not w.completed and not w.skipped]

        return plan, goal, {
            'week': current_week,
            'day': current_dow,
            'existing': existing,
            'stale': stale,
            'kept': len(existing) - len(stale),
            'completed': [w for w in existing if w.completed],
            'skipped': [w for w in existing if w.skipped],
        }

    def regenerate_from(self, plan_id, from_date=None, athlete_context=None,
                        instructions=None):
        """Rebuild a plan's workouts from `from_date` onward, leaving earlier
        ones untouched.

        Completed sessions carry their linked activity, AI feedback and actual
        metrics on the workout row, so regenerating a whole plan would discard
        the athlete's training history. This replaces only what has not happened
        yet, which is also the only part a coach can still change.

        athlete_context is the athlete's own account of what changed ("legs
        still heavy after a 21km hike") and is passed to the model verbatim.
        instructions are requirements agreed with the athlete for the rest of
        the plan; like the goal's notes, they override the default methodology.

        Returns (replaced_count, kept_count).
        """
        db = SessionLocal()
        try:
            plan, goal, split = self._regeneration_split(db, plan_id, from_date)
            existing, stale = split['existing'], split['stale']
            current_week, current_dow = split['week'], split['day']
            kept = split['kept']

            plan_data = self._generate_with_ai(
                goal,
                plan.total_weeks,
                from_week=current_week,
                from_day=current_dow,
                completed=split['completed'],
                skipped=split['skipped'],
                athlete_context=athlete_context,
                instructions=instructions,
            )

            for workout in stale:
                db.delete(workout)
            db.flush()

            # Slots still occupied — either in the past or run early. Generating
            # over one of these would leave two workouts on the same day.
            occupied = {(w.week_number, w.day_of_week) for w in existing if w not in stale}

            replaced = 0
            for workout_data in plan_data['workouts']:
                day = workout_data['day']
                week = workout_data['week']
                if day < 0 or day > 6 or week < current_week:
                    continue
                if week == current_week and day < current_dow:
                    continue
                if (week, day) in occupied:
                    continue
                db.add(_build_workout(plan.id, workout_data))
                replaced += 1

            db.commit()
            return replaced, kept

        finally:
            db.close()

    def _generate_with_ai(self, goal, weeks_available, from_week=None,
                          from_day=0, completed=None, skipped=None,
                          athlete_context=None, instructions=None):
        resuming = from_week is not None and from_week > 1
        resume_block = ''
        if from_week is not None:
            day_names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday',
                         'Friday', 'Saturday', 'Sunday']
            resume_block = f"""

RESUMING AN IN-PROGRESS PLAN:
  You are rewriting this plan from week {from_week}, {day_names[from_day]} onward.
  Weeks 1-{max(from_week - 1, 0)} have already been run and must NOT be returned.
  Return workouts only for week {from_week} day {from_day} onward, through week {weeks_available}.
  Keep the same week numbering — the first week you return is week {from_week}, not week 1.
"""
            if completed:
                done = sorted(completed, key=lambda w: (w.week_number, w.day_of_week))[-12:]
                lines = '\n'.join(
                    f"  wk{w.week_number} {day_names[w.day_of_week][:3]} {w.workout_type}"
                    f" {w.distance_km or 0:.1f}km"
                    + (f" — actually ran {w.actual_distance_km:.1f}km"
                       f" @ {w.actual_avg_pace}" if w.actual_distance_km else "")
                    for w in done
                )
                resume_block += (
                    f"\n  What the athlete has actually completed so far:\n{lines}\n"
                    "  Use this to judge whether the remaining weeks should progress, "
                    "hold, or back off.\n"
                )
            if skipped:
                recent = sorted(skipped, key=lambda w: (w.week_number, w.day_of_week))[-8:]
                lines = '\n'.join(
                    f"  wk{w.week_number} {day_names[w.day_of_week][:3]} {w.workout_type}"
                    + (f" — {w.skipped_reason}" if w.skipped_reason else "")
                    for w in recent
                )
                resume_block += (
                    f"\n  Sessions the athlete deliberately skipped (they stay on the plan "
                    f"as a record; do not return them):\n{lines}\n"
                )
            if athlete_context:
                resume_block += (
                    f"\n  Why the plan is being rewritten, in the athlete's words:\n"
                    f"  \"{athlete_context}\"\n"
                    "  Take this into account when setting the first days back.\n"
                )

        requirements_block = _requirements_block(goal, instructions)

        system_prompt = f"""You are an elite, data-driven running coach creating a training plan.

GOAL:
  Distance: {goal.race_distance}
  Race Date: {goal.race_date.strftime('%Y-%m-%d')} ({weeks_available} weeks away)
  Target Time: {self._format_time(goal.target_time_seconds) if goal.target_time_seconds else 'Not specified'}{resume_block}{requirements_block}

You have access to the athlete's data via tools. Before creating the plan, you MUST research their profile and current training state:

1. Use athlete_profile to get the athlete's physiological profile (HR zones, pace zones, age, weight, race history, preferences, max run days/week)
2. Use garmin_week_summary (with weeks_ago 0 through 3) to understand recent weekly volume and training load
3. Use garmin_records to check personal records (times are in seconds)
4. Use garmin_activities to review recent runs (distances, paces, heart rates)
5. Use garmin_race_predictions to get current predicted race times based on VO2max fitness
6. Use recent_load to see the last 10 days of ALL activity (walks, hikes, cycling, swimming as well as runs) and recovery markers

Analyze this data carefully. Pay particular attention to recent weekly volume trends — your plan's Week 1 must be calibrated to where the athlete actually is, not where you'd ideally like them to be.

COACHING METHODOLOGY (defaults; the athlete's requirements above override any of these):
- All paces derived from athlete's HR zones and race history, not generic tables
- Easy runs strictly below Z2 HR ceiling
- Tempo/threshold at lactate threshold HR
- Intervals at VO2max effort
- Respect max run days/week preference
- Long runs on weekends (day 5=Saturday or 6=Sunday)
- Quality sessions on days 1 (Tue) and 3 (Thu)
- Recovery week every 3-4 weeks
- Consider cross-training on rest days, using only equipment listed in athlete_profile (bodyweight or none if nothing is listed)
- Walking and hiking distance is real leg load even though it is not running volume and Garmin scores it as low training effect. A long walk or hike in the last few days means the first days of the plan should be easy or rest, not quality.

After researching, return ONLY valid JSON:
{{
    "name": "Plan name",
    "description": "2-3 sentence overview",
    "phase_type": "race-specific" or "preparatory",
    "rationale": "Why this approach for THIS athlete based on their actual data",
    "total_weeks": {weeks_available},
    "workouts": [
        {{
            "week": 1,
            "day": 0,
            "type": "easy|tempo|intervals|long|rest|cross-train",
            "description": "Workout description with specific details",
            "distance_km": number (REQUIRED, 0 for rest),
            "target_pace": "M:SS/km or M:SS-M:SS/km (REQUIRED, n/a for rest)",
            "coaching_tip": "Physiological purpose (1 sentence)",
            "steps": [ ... see WORKOUT STEPS below ... ]
        }}
    ]
}}

Every workout MUST have distance_km (number) and target_pace (string).
Plan all 7 days per week.

{STEPS_PROMPT}"""

        plan_model = os.getenv('PLAN_MODEL')

        if resuming:
            ask = (f"Research my recent training data using the available tools, then rewrite "
                   f"my {goal.race_distance} plan from week {from_week} onward. Base all paces "
                   f"on my actual HR zones and race history, and calibrate the remaining weeks "
                   f"to what I have actually been running, not to what the original plan assumed.")
        else:
            ask = (f"Research my recent training data using the available tools, then create a "
                   f"{weeks_available}-week plan for my {goal.race_distance} race. Base all paces "
                   f"on my actual HR zones and race history. Pay close attention to my recent "
                   f"weekly volumes when setting Week 1 volume.")

        messages = [{'role': 'user', 'content': [{'text': ask}]}]

        with ai_usage.tagged(ai_usage.PLAN, self.user.id, ref_id=goal.id,
                             detail='rebuild' if from_week is not None else 'new'):
            response = self.llm.converse_with_tool_handler(
                messages=messages,
                tools=GARMIN_MCP_TOOLS,
                tool_handler=self.mcp_handler.execute_tool,
                system_prompt=system_prompt,
                max_iterations=10,
                # Every non-rest workout now carries a steps array, roughly tripling
                # the plan's output size. ResponseTruncated surfaces an overrun.
                max_tokens=getattr(self.llm, 'plan_max_tokens', 32000),
                model_id=plan_model
            )

        content = ''
        for block in response['content']:
            if 'text' in block:
                content += block['text']

        if '```json' in content:
            content = content.split('```json')[1].split('```')[0]
        elif '```' in content:
            content = content.split('```')[1].split('```')[0]

        try:
            plan_data = json.loads(content.strip())
        except json.JSONDecodeError as e:
            raise ValueError(f"Failed to parse AI response: {e}\nResponse: {content[:500]}")

        return plan_data

    def _format_time(self, seconds):
        if not seconds:
            return None
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        if hours > 0:
            return f"{hours}:{minutes:02d}:{secs:02d}"
        return f"{minutes}:{secs:02d}"
