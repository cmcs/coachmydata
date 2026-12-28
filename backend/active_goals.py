"""The athlete's active goals as the coach's prompts list them: facts only
(date, target, which one the training plan is for). How much each race matters
is left to the coach and the athlete."""
from coaching_prompt import _format_seconds_as_time
from models import Goal, TrainingPlan


def _when(days):
    if days < 0:
        return 'race day has passed'
    if days == 0:
        return 'race day'
    if days < 14:
        return f"{days} day{'' if days == 1 else 's'} away"
    return f"{round(days / 7)} weeks away"


def active_plan(db, user_id):
    """The athlete's one active training plan, or None"""
    return (db.query(TrainingPlan)
            .filter(TrainingPlan.user_id == user_id, TrainingPlan.status == 'active')
            .order_by(TrainingPlan.created_at.desc()).first())


def active_goals_text(db, user_id, day):
    """One line per active goal, earliest race first, counted from `day`; None without any"""
    goals = (db.query(Goal).filter(Goal.user_id == user_id, Goal.status == 'active')
             .order_by(Goal.race_date).all())
    if not goals:
        return None
    plan = active_plan(db, user_id)
    lines = []
    for goal in goals:
        race = goal.race_date.date()
        line = f"- {goal.name} ({goal.race_distance}): {race.day} {race:%b %Y}, {_when((race - day).days)}"
        if goal.target_time_seconds:
            line += f", target {_format_seconds_as_time(goal.target_time_seconds)}"
        if plan and plan.goal_id == goal.id:
            line += ". The current training plan is for this goal"
        lines.append(line)
    return '\n'.join(lines)
