"""Changing a goal, from the Goals screen or by the coach.

A training plan is written for its goal once and doesn't follow it afterwards,
so a change of date, distance or target comes back with what the plan needs to
catch up. Its sessions are never touched here: a rebuild is slow, costs money
and replaces upcoming sessions, so it's the athlete's call."""
from datetime import datetime, timedelta

from models import TrainingPlan

STATUSES = ('active', 'achieved', 'missed', 'cancelled')
FIELDS = ('name', 'race_distance', 'race_date', 'target_time_seconds', 'notes', 'status')


def _week(day):
    """The Monday of the day's Monday-Sunday week"""
    return day - timedelta(days=day.weekday())


def apply_changes(db, goal, data):
    """Set the FIELDS present in `data` on the goal (not committed). Returns
    plan_notice's answer. ValueError for a date that can't be read or an
    unknown status."""
    if data.get('status', 'active') not in STATUSES:
        raise ValueError(f"Unknown goal status: {data['status']}")
    old_status = goal.status
    before = (goal.race_distance, goal.race_date.date(), goal.target_time_seconds)
    for field in FIELDS:
        if field not in data:
            continue
        value = data[field]
        if field == 'race_date':
            value = datetime.fromisoformat(value.replace('Z', '+00:00')).replace(tzinfo=None)
        elif field == 'target_time_seconds':
            value = value or None
        setattr(goal, field, value)
    if (goal.status == 'active') != (old_status == 'active'):
        _plan_follows_status(db, goal)
    return plan_notice(db, goal, *before)


def _plan_follows_status(db, goal):
    """A goal that's no longer active ends its current plan. Making it active
    again brings that plan back, unless another goal has the current plan now."""
    def plans(status):
        return db.query(TrainingPlan).filter(TrainingPlan.user_id == goal.user_id,
                                             TrainingPlan.status == status)
    if goal.status != 'active':
        for plan in plans('active').filter(TrainingPlan.goal_id == goal.id):
            plan.status = 'ended'
    elif not plans('active').first():
        plan = (plans('ended').filter(TrainingPlan.goal_id == goal.id)
                .order_by(TrainingPlan.created_at.desc()).first())
        if plan:
            plan.status = 'active'


def plan_notice(db, goal, old_distance, old_date, old_target):
    """What the goal's active plan needs after the change, as {'needs':
    'new_plan' | 'rebuild', 'message'}; None without such a plan, or when its
    date, distance and target are as they were.

    A rebuild keeps the plan's number of weeks, so a race that moves to another
    week needs a new plan."""
    new_date = goal.race_date.date()
    changed = [label for label, differs in (
        ('distance', goal.race_distance != old_distance),
        ('date', new_date != old_date),
        ('target', goal.target_time_seconds != old_target)) if differs]
    if not changed:
        return None
    plan = db.query(TrainingPlan).filter(TrainingPlan.goal_id == goal.id,
                                         TrainingPlan.status == 'active').first()
    if not plan:
        return None
    new_plan = 'distance' in changed or _week(new_date) != _week(old_date)
    what = ' and '.join(filter(None, [', '.join(changed[:-1]), changed[-1]]))
    todo = ('Generate a new plan for this goal to replace it.' if new_plan else
            'To update it, ask the coach to rebuild the rest of the plan.')
    return {'needs': 'new_plan' if new_plan else 'rebuild',
            'message': f'Your training plan "{plan.name}" still uses the old {what}. {todo}'}
