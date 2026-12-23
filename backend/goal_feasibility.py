"""
Goal feasibility assessment — Claude queries Garmin data via MCP tools, then
judges whether a proposed race goal (distance + date + target time) is
realistic, in the voice of an experienced running coach.

Ephemeral by design (see docs/design/goal-feasibility.md, Decisions #6): this
runs once at goal-creation time and is not persisted anywhere.
"""
import ai_usage
from datetime import datetime
import json
import os

from llm_client import get_llm_client
from mcp_tools import GARMIN_MCP_TOOLS
from mcp_handler import MCPHandler

# Scoped to the factors in docs/design/goal-feasibility.md's "Coaching
# Best-Practice Considerations" — not the full tool catalog.
FEASIBILITY_TOOL_NAMES = {
    'athlete_profile',
    'garmin_race_predictions',
    'garmin_records',
    'garmin_week_summary',
}
FEASIBILITY_TOOLS = [
    tool for tool in GARMIN_MCP_TOOLS
    if tool['toolSpec']['name'] in FEASIBILITY_TOOL_NAMES
]

DISTANCE_LABELS = {
    '5k': '5K',
    '10k': '10K',
    'half': 'Half Marathon',
    'marathon': 'Marathon',
}


def _format_time(seconds):
    if not seconds:
        return None
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def assess_goal_feasibility(user, user_settings, race_distance, race_date, target_time_seconds):
    """Returns {'verdict', 'narrative', 'suggested_target_seconds'}.

    race_date: datetime, naive or timezone-aware. target_time_seconds:
    required — per Decisions #3, the assessment only runs once a target
    time exists; callers should not invoke this without one.
    """
    if not target_time_seconds:
        raise ValueError('target_time_seconds is required for a feasibility assessment')

    # goal.race_date is naive everywhere else in this codebase (SQLite
    # strips tzinfo on round-trip), but this runs before a Goal exists, so a
    # caller passing the freshly-parsed request value straight through can
    # hand us a timezone-aware datetime instead. Match datetime.now()'s
    # awareness to whatever we were given rather than assuming naive.
    now = datetime.now(race_date.tzinfo) if race_date.tzinfo else datetime.now()
    weeks_available = max((race_date - now).days, 0) / 7
    distance_label = DISTANCE_LABELS.get(race_distance, race_distance)

    system_prompt = f"""You are an experienced running coach assessing whether a proposed race goal is realistic, before the athlete commits to it.

PROPOSED GOAL:
  Distance: {distance_label}
  Race Date: {race_date.strftime('%Y-%m-%d')} ({weeks_available:.1f} weeks away)
  Target Time: {_format_time(target_time_seconds)}

Research the athlete via tools before judging anything:
1. athlete_profile — age, HR/pace zones, race history, preferences. Recovery capacity and realistic weekly commitment shift with age and life context, not just fitness numbers.
2. garmin_race_predictions — current VO2max-based predicted times. The primary fitness baseline to compare the target against.
3. garmin_records — actual recent PRs for this or an equivalent distance.
4. garmin_week_summary with weeks_ago=0 and num_weeks=13 — at least a 12-week window, not just the last few weeks. Recent weeks alone can be unrepresentative (e.g. still recovering from a recent race), so read the bigger picture of volume and consistency, and weigh the race-prediction/fitness-trend signal alongside raw volume.

HOW TO JUDGE FEASIBILITY:
- Training cycle length vs. distance: a meaningful target push needs roughly 5K/10K ~6-8 weeks, half marathon ~8-12 weeks, marathon ~12-16+ weeks. Shorter is fine for a conservative goal; a real jump needs the longer end.
- Size of the jump vs. current fitness: compare the target against the race predictions and recent PRs. Over a SINGLE training cycle, roughly 2-5% improvement off a recent comparable result is a normal "achievable with commitment" ask for a trained runner. This is not a hard ceiling — for a longer-horizon goal (many months out), a bigger cumulative improvement can be realistic if it's built progressively across multiple cycles rather than assumed in one jump. Novice runners (thin race history) can also safely target larger relative jumps; well-trained runners see smaller marginal gains.
- Current training base: does recent volume/consistency support this distance and target at all, or is there a big gap to close first?
- Data sufficiency: if the athlete has little race history or Garmin data, do NOT fabricate a confident numeric verdict — fall back to general best-practice heuristics (cycle length, typical jump sizes) and say plainly that the read is less precise.

VERDICT SHAPE — never return a bare label:
- "unrealistic": too big a jump for this training cycle, or not enough time to prepare safely. Pair this with a concrete, achievable alternative target and say why THAT number works.
- "achievable": realistic, but be honest about the level of commitment/consistency it will actually take.
- "conservative": comfortably inside current fitness — say what's being left on the table and suggest a more ambitious number.

Example of the tone and shape wanted: "Sub-20 is too big a step for one training cycle, but 20:30 is achievable with solid commitment and builds a platform for further gains." Name a number whenever the verdict is "unrealistic" or "conservative" — "achievable" only needs one if you're suggesting a tighter or looser target than what was proposed.

After researching, return ONLY valid JSON, no other text:
{{
    "verdict": "unrealistic" | "achievable" | "conservative",
    "narrative": "1-3 sentences in a supportive but honest coaching voice — specific, not generic cheerleading. Reference the athlete's actual data where it informed the judgment.",
    "suggested_target_seconds": number or null
}}

suggested_target_seconds is the concrete alternative time mentioned in the narrative for "unrealistic" or "conservative" verdicts (same units as the proposed target: total seconds). Use null for "achievable" unless you're suggesting an adjustment."""

    messages = [
        {
            'role': 'user',
            'content': [{'text': f"Research my current fitness and training data, then assess whether a {distance_label} in {_format_time(target_time_seconds)} by {race_date.strftime('%Y-%m-%d')} is a realistic goal for me."}]
        }
    ]

    llm = get_llm_client()
    mcp_handler = MCPHandler(user, user_settings)

    with ai_usage.tagged(ai_usage.GOAL_CHECK, user.id, detail=race_distance):
        response = llm.converse_with_tool_handler(
            messages=messages,
            tools=FEASIBILITY_TOOLS,
            tool_handler=mcp_handler.execute_tool,
            system_prompt=system_prompt,
            max_iterations=8,
            max_tokens=1500,
            model_id=os.getenv('PLAN_MODEL')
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
        result = json.loads(content.strip())
    except json.JSONDecodeError as e:
        raise ValueError(f"Failed to parse feasibility assessment: {e}\nResponse: {content[:500]}")

    if result.get('verdict') not in ('unrealistic', 'achievable', 'conservative'):
        raise ValueError(f"Unexpected verdict value: {result.get('verdict')!r}")

    return {
        'verdict': result['verdict'],
        'narrative': result.get('narrative', ''),
        'suggested_target_seconds': result.get('suggested_target_seconds'),
    }
