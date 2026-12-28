"""
Handler for training plan tools
"""
from datetime import datetime, timedelta
from models import Goal, TrainingPlan, TrainingWorkout, PlanAdjustment
from database import SessionLocal
from plan_generator import PlanGenerator, plan_monday, _build_workout
from garmin_workout import normalize_steps
from goal_edit import apply_changes
import json

DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

# Tools that change the plan — the chat endpoint tells the UI to reload when
# one of these succeeds.
MUTATING_TOOLS = {'create_goal', 'update_goal', 'generate_training_plan', 'update_training_plan',
                  'mark_workout_complete', 'skip_workout', 'unskip_workout',
                  'reschedule_workouts', 'rebuild_plan_from'}


class RescheduleError(ValueError):
    """A proposed change the plan can't take. Nothing has been written."""


def _snapshot(w):
    return {'week': w.week_number, 'day': w.day_of_week, 'type': w.workout_type,
            'description': w.description, 'distance_km': w.distance_km,
            'target_pace': w.target_pace}


def _log_adjustment(db, plan, user_id, kind, reason, summary, changes):
    db.add(PlanAdjustment(plan_id=plan.id, user_id=user_id, kind=kind,
                          reason=reason, summary=summary, changes=changes))


def owned_workout(db, user_id, workout_id):
    """(workout, plan) if the workout is on one of this user's plans, else (None, None)."""
    row = db.query(TrainingWorkout, TrainingPlan).join(
        TrainingPlan, TrainingPlan.id == TrainingWorkout.plan_id
    ).filter(
        TrainingWorkout.id == workout_id,
        TrainingPlan.user_id == user_id
    ).first()
    return row if row else (None, None)


def set_skipped(db, user_id, workout_id, skipped, reason=None):
    """Skip or un-skip one workout and log it. Shared by the chat tool and the
    Skip button's endpoint so both paths leave the same trail."""
    workout, plan = owned_workout(db, user_id, workout_id)
    if not workout:
        raise LookupError('Workout not found')
    if workout.completed:
        raise ValueError('That session is already completed')
    if bool(workout.skipped) == skipped:
        return workout, plan

    workout.skipped = skipped
    workout.skipped_reason = (reason or None) if skipped else None
    label = f"wk{workout.week_number} {DAY_NAMES[workout.day_of_week][:3]} {workout.workout_type}"
    _log_adjustment(db, plan, user_id, 'skip' if skipped else 'unskip', reason,
                    f"{'Skipped' if skipped else 'Restored'} {label}",
                    [{'workout_id': workout.id, 'action': 'skip' if skipped else 'unskip',
                      'before': _snapshot(workout)}])
    db.commit()
    return workout, plan


def _workout_json(w, monday=None):
    """The fields the coach needs to see and edit a session."""
    out = {
        'id': w.id,
        'week': w.week_number,
        'day': DAY_NAMES[w.day_of_week],
        'day_index': w.day_of_week,
        'type': w.workout_type,
        'description': w.description,
        'distance_km': w.distance_km,
        'target_pace': w.target_pace,
        'completed': w.completed,
        'skipped': bool(w.skipped),
    }
    if monday is not None:
        out['date'] = str(monday + timedelta(weeks=w.week_number - 1, days=w.day_of_week))
    if w.skipped_reason:
        out['skipped_reason'] = w.skipped_reason
    if w.adjustment_note:
        out['adjustment_note'] = w.adjustment_note
    if w.structured_steps:
        out['steps'] = w.structured_steps.get('steps')
    return out


class PlanToolHandler:
    """Handles training plan tool execution"""

    def __init__(self, user, user_settings):
        self.user = user
        self.settings = user_settings

    def execute_tool(self, tool_name, tool_input):
        """Execute a plan tool and return result"""
        handlers = {
            'list_goals': self._list_goals,
            'create_goal': self._create_goal,
            'update_goal': self._update_goal,
            'generate_training_plan': self._generate_training_plan,
            'list_training_plans': self._list_training_plans,
            'get_training_plan': self._get_training_plan,
            'update_training_plan': self._update_training_plan,
            'mark_workout_complete': self._mark_workout_complete,
            'get_current_week_workouts': self._get_current_week_workouts,
            'get_upcoming_workouts': self._get_upcoming_workouts,
            'skip_workout': self._skip_workout,
            'unskip_workout': self._unskip_workout,
            'reschedule_workouts': self._reschedule_workouts,
            'preview_rebuild': self._preview_rebuild,
            'rebuild_plan_from': self._rebuild_plan_from,
        }

        handler = handlers.get(tool_name)
        if not handler:
            return {'error': f'Unknown tool: {tool_name}'}

        try:
            return handler(tool_input)
        except Exception as e:
            import traceback
            traceback.print_exc()
            return {'error': str(e)}

    def _list_goals(self, params):
        """List the active goals"""
        db = SessionLocal()
        try:
            goals = db.query(Goal).filter(
                Goal.user_id == self.user.id, Goal.status == 'active'
            ).order_by(Goal.race_date).all()

            return {
                'goals': [{
                    'id': g.id,
                    'name': g.name,
                    'race_distance': g.race_distance,
                    'race_date': g.race_date.isoformat(),
                    'target_time_seconds': g.target_time_seconds,
                    'notes': g.notes,
                    'status': g.status
                } for g in goals]
            }
        finally:
            db.close()

    def _create_goal(self, params):
        """Create a new goal"""
        db = SessionLocal()
        try:
            race_date = datetime.fromisoformat(params['race_date'])

            goal = Goal(
                user_id=self.user.id,
                name=params['name'],
                race_distance=params['race_distance'],
                race_date=race_date,
                target_time_seconds=params.get('target_time_seconds'),
                notes=params.get('notes', '')
            )

            db.add(goal)
            db.commit()
            db.refresh(goal)

            return {
                'success': True,
                'goal_id': goal.id,
                'message': f'Goal "{goal.name}" created successfully'
            }
        finally:
            db.close()

    def _update_goal(self, params):
        """Change a goal's details; the training plan is left as it is"""
        db = SessionLocal()
        try:
            goal = db.query(Goal).filter(Goal.id == params['goal_id'],
                                         Goal.user_id == self.user.id).first()
            if not goal:
                return {'error': 'Goal not found'}
            notice = apply_changes(db, goal, {k: v for k, v in params.items() if k != 'status'})
            db.commit()
            result = {
                'success': True,
                'goal': {
                    'id': goal.id,
                    'name': goal.name,
                    'race_distance': goal.race_distance,
                    'race_date': goal.race_date.date().isoformat(),
                    'target_time_seconds': goal.target_time_seconds,
                    'notes': goal.notes
                }
            }
            if notice:
                result['plan_notice'] = notice
            return result
        finally:
            db.close()

    def _generate_training_plan(self, params):
        """Generate a training plan for a goal"""
        db = SessionLocal()
        try:
            goal_id = params['goal_id']

            # Check if goal exists
            goal = db.query(Goal).filter(Goal.id == goal_id, Goal.user_id == self.user.id).first()
            if not goal:
                return {'error': 'Goal not found'}

            # Generate plan
            generator = PlanGenerator(self.user, self.settings)
            plan = generator.generate_plan(goal_id, instructions=params.get('instructions'))

            return {
                'success': True,
                'plan_id': plan.id,
                'plan_name': plan.name,
                'phase_type': plan.phase_type,
                'total_weeks': plan.total_weeks,
                'rationale': plan.rationale,
                'message': f'Training plan "{plan.name}" generated successfully'
            }
        finally:
            db.close()

    def _list_training_plans(self, params):
        """List all training plans"""
        db = SessionLocal()
        try:
            plans = db.query(TrainingPlan).filter(
                TrainingPlan.user_id == self.user.id
            ).order_by(TrainingPlan.created_at.desc()).all()

            result = []
            for plan in plans:
                workout_count = db.query(TrainingWorkout).filter(
                    TrainingWorkout.plan_id == plan.id
                ).count()

                completed_count = db.query(TrainingWorkout).filter(
                    TrainingWorkout.plan_id == plan.id,
                    TrainingWorkout.completed == True
                ).count()

                result.append({
                    'id': plan.id,
                    'name': plan.name,
                    'description': plan.description,
                    'phase_type': plan.phase_type,
                    'total_weeks': plan.total_weeks,
                    'status': plan.status,
                    'workout_count': workout_count,
                    'completed_count': completed_count,
                    'start_date': plan.start_date.isoformat() if plan.start_date else None,
                    'race_date': plan.race_date.isoformat() if plan.race_date else None
                })

            return {'plans': result}
        finally:
            db.close()

    def _get_training_plan(self, params):
        """A training plan with its workouts grouped by week, all of them or
        from_week to to_week. Kept small, as it stays in the chat for every
        later reply: a workout leaves out the fields that are empty or false"""
        db = SessionLocal()
        try:
            plan = db.query(TrainingPlan).filter(
                TrainingPlan.id == params['plan_id'],
                TrainingPlan.user_id == self.user.id
            ).first()

            if not plan:
                return {'error': 'Plan not found'}

            query = db.query(TrainingWorkout).filter(TrainingWorkout.plan_id == plan.id)
            if params.get('from_week') is not None:
                query = query.filter(TrainingWorkout.week_number >= params['from_week'])
            if params.get('to_week') is not None:
                query = query.filter(TrainingWorkout.week_number <= params['to_week'])

            weeks = {}
            for w in query.order_by(TrainingWorkout.week_number, TrainingWorkout.day_of_week):
                fields = {
                    'id': w.id,
                    'day_of_week': w.day_of_week,
                    'workout_type': w.workout_type,
                    'description': w.description,
                    'distance_km': w.distance_km,
                    'target_pace': w.target_pace,
                    'completed': bool(w.completed),
                    'skipped': bool(w.skipped),
                    'skipped_reason': w.skipped_reason,
                    'adjustment_note': w.adjustment_note,
                }
                # Not a plain truth test: day 0 is Monday, and 0 km is a rest day
                weeks.setdefault(w.week_number, []).append(
                    {k: v for k, v in fields.items() if v is not None and v is not False and v != ''})

            return {
                'plan': {
                    'id': plan.id,
                    'name': plan.name,
                    'description': plan.description,
                    'phase_type': plan.phase_type,
                    'rationale': plan.rationale,
                    'total_weeks': plan.total_weeks,
                    'status': plan.status
                },
                'weeks': [{'week_number': n, 'workouts': ws} for n, ws in weeks.items()]
            }
        finally:
            db.close()

    def _update_training_plan(self, params):
        """Update a training plan"""
        db = SessionLocal()
        try:
            plan = db.query(TrainingPlan).filter(
                TrainingPlan.id == params['plan_id'],
                TrainingPlan.user_id == self.user.id
            ).first()

            if not plan:
                return {'error': 'Plan not found'}

            if 'description' in params:
                plan.description = params['description']
            if 'rationale' in params:
                plan.rationale = params['rationale']
            if 'status' in params:
                plan.status = params['status']

            db.commit()

            return {
                'success': True,
                'message': f'Plan "{plan.name}" updated successfully'
            }
        finally:
            db.close()

    def _mark_workout_complete(self, params):
        """Mark a workout as complete"""
        db = SessionLocal()
        try:
            workout, _ = owned_workout(db, self.user.id, params['workout_id'])

            if not workout:
                return {'error': 'Workout not found'}

            workout.completed = True
            workout.completed_at = datetime.utcnow()
            if 'activity_id' in params:
                workout.actual_activity_id = params['activity_id']

            db.commit()

            return {
                'success': True,
                'message': 'Workout marked as complete'
            }
        finally:
            db.close()

    @staticmethod
    def _plan_monday(plan_start):
        """Return the Monday on or immediately after plan_start (the first Monday of week 1)."""
        return plan_monday(plan_start)

    def _get_current_week_workouts(self, params):
        """Get current week's workouts from active plan"""
        db = SessionLocal()
        try:
            plan = db.query(TrainingPlan).filter(
                TrainingPlan.user_id == self.user.id,
                TrainingPlan.status == 'active'
            ).order_by(TrainingPlan.created_at.desc()).first()

            if not plan:
                return {'message': 'No active training plan'}

            today = datetime.now().date()

            if not plan.start_date:
                week_monday = today - timedelta(days=today.weekday())
                current_week = 1
            else:
                first_monday = self._plan_monday(plan.start_date)
                current_week = (today - first_monday).days // 7 + 1
                # Outside the plan, say so rather than showing week 1 or the last
                # week as if it were this one (the coach kept asking again for
                # today and tomorrow, which weren't in it)
                if current_week < 1 or current_week > plan.total_weeks:
                    ended = current_week > plan.total_weeks
                    when = (first_monday + timedelta(weeks=plan.total_weeks, days=-1)) if ended else first_monday
                    return {
                        'plan_name': plan.name,
                        'total_weeks': plan.total_weeks,
                        'today': str(today),
                        'message': (f"The plan ended on {when}: nothing is planned this week." if ended
                                    else f"The plan starts on {when}: nothing is planned this week."),
                        'workouts': [],
                    }
                # Advance to the actual current week
                week_monday = first_monday + timedelta(weeks=current_week - 1)

            workouts = db.query(TrainingWorkout).filter(
                TrainingWorkout.plan_id == plan.id,
                TrainingWorkout.week_number == current_week
            ).order_by(TrainingWorkout.day_of_week).all()

            day_names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

            return {
                'plan_name': plan.name,
                'current_week': current_week,
                'total_weeks': plan.total_weeks,
                'today': str(today),
                'week_start': str(week_monday),
                'workouts': [{
                    **_workout_json(w),
                    'date': str(week_monday + timedelta(days=w.day_of_week)),
                    'is_today': (week_monday + timedelta(days=w.day_of_week)) == today,
                    'intervals': w.intervals,
                    'notes': w.notes,
                } for w in workouts],
                'recent_adjustments': self._recent_adjustments(db, plan.id),
            }
        finally:
            db.close()

    def _get_upcoming_workouts(self, params):
        """Get upcoming workouts for next N days"""
        db = SessionLocal()
        try:
            days_ahead = params.get('days', 7)

            plan = db.query(TrainingPlan).filter(
                TrainingPlan.user_id == self.user.id,
                TrainingPlan.status == 'active'
            ).order_by(TrainingPlan.created_at.desc()).first()

            if not plan:
                return {'message': 'No active training plan'}

            today = datetime.now().date()

            if not plan.start_date:
                monday = today - timedelta(days=today.weekday())
            else:
                monday = self._plan_monday(plan.start_date)

            workouts = db.query(TrainingWorkout).filter(
                TrainingWorkout.plan_id == plan.id
            ).order_by(TrainingWorkout.week_number, TrainingWorkout.day_of_week).all()

            day_names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
            upcoming = []

            for w in workouts:
                workout_date = monday + timedelta(weeks=w.week_number - 1, days=w.day_of_week)
                days_from_now = (workout_date - today).days
                if 0 <= days_from_now <= days_ahead:
                    upcoming.append({
                        **_workout_json(w),
                        'date': str(workout_date),
                        'days_from_now': days_from_now,
                        'is_today': days_from_now == 0,
                    })

            return {
                'plan_name': plan.name,
                'today': str(today),
                'workouts': upcoming
            }
        finally:
            db.close()

    # ── Adapting the plan ────────────────────────────────────────────

    def _active_plan(self, db):
        return db.query(TrainingPlan).filter(
            TrainingPlan.user_id == self.user.id,
            TrainingPlan.status == 'active'
        ).order_by(TrainingPlan.created_at.desc()).first()

    @staticmethod
    def _recent_adjustments(db, plan_id, limit=8):
        rows = db.query(PlanAdjustment).filter(
            PlanAdjustment.plan_id == plan_id
        ).order_by(PlanAdjustment.created_at.desc()).limit(limit).all()
        return [{'date': a.created_at.strftime('%Y-%m-%d') if a.created_at else None,
                 'kind': a.kind, 'summary': a.summary, 'reason': a.reason} for a in rows]

    def _skip_workout(self, params):
        db = SessionLocal()
        try:
            try:
                workout, _ = set_skipped(db, self.user.id, params['workout_id'], True,
                                         params.get('reason'))
            except (LookupError, ValueError) as e:
                return {'error': str(e)}
            return {'success': True,
                    'message': f"Skipped {DAY_NAMES[workout.day_of_week]} {workout.workout_type}"}
        finally:
            db.close()

    def _unskip_workout(self, params):
        db = SessionLocal()
        try:
            try:
                workout, _ = set_skipped(db, self.user.id, params['workout_id'], False)
            except (LookupError, ValueError) as e:
                return {'error': str(e)}
            return {'success': True,
                    'message': f"Restored {DAY_NAMES[workout.day_of_week]} {workout.workout_type}"}
        finally:
            db.close()

    def _reschedule_workouts(self, params):
        db = SessionLocal()
        try:
            plan = self._active_plan(db)
            if not plan:
                return {'error': 'No active training plan'}
            try:
                result = apply_reschedule(db, plan, self.user.id, params.get('changes') or [],
                                          params.get('reason'))
            except RescheduleError as e:
                db.rollback()
                return {'error': str(e), 'applied': False}
            return {'success': True, **result}
        finally:
            db.close()

    def _preview_rebuild(self, params):
        db = SessionLocal()
        try:
            plan = self._active_plan(db)
            if not plan:
                return {'error': 'No active training plan'}
            plan_id = plan.id
        finally:
            db.close()
        from_date = _parse_date(params.get('from_date'))
        return PlanGenerator(self.user, self.settings).preview_regeneration(plan_id, from_date)

    def _rebuild_plan_from(self, params):
        db = SessionLocal()
        try:
            plan = self._active_plan(db)
            if not plan:
                return {'error': 'No active training plan'}
            plan_id = plan.id
        finally:
            db.close()

        from_date = _parse_date(params.get('from_date'))
        reason = params.get('reason')
        replaced, kept = PlanGenerator(self.user, self.settings).regenerate_from(
            plan_id, from_date, athlete_context=reason,
            instructions=params.get('instructions'))

        db = SessionLocal()
        try:
            plan = db.query(TrainingPlan).filter(TrainingPlan.id == plan_id).first()
            _log_adjustment(db, plan, self.user.id, 'rebuild', reason,
                            f"Rebuilt from {from_date or datetime.now().date()}: "
                            f"{replaced} sessions replaced, {kept} kept", None)
            db.commit()
        finally:
            db.close()
        return {'success': True, 'replaced': replaced, 'kept': kept,
                'message': 'Plan rebuilt. Moved or new sessions need re-sending to the watch.'}


def _parse_date(value):
    if not value:
        return None
    return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()


_EDITABLE = ('type', 'description', 'distance_km', 'target_pace', 'steps')


def apply_reschedule(db, plan, user_id, changes, reason, today=None):
    """Apply a batch of workout changes to `plan`, all or nothing.

    The coach decides what should change; this only checks the result is a
    plan the app can hold — one session per day, nothing rewritten that has
    already happened — and records it. Raises RescheduleError without writing
    anything if any change is invalid.
    """
    if not changes:
        raise RescheduleError('No changes given')
    today = today or datetime.now().date()
    monday = plan_monday(plan.start_date)

    def date_of(week, day):
        return monday + timedelta(weeks=week - 1, days=day)

    def label(week, day):
        return f"wk{week} {DAY_NAMES[day][:3]}"

    def check_slot(week, day, what):
        if not isinstance(week, int) or not isinstance(day, int):
            raise RescheduleError(f'{what}: week and day must be integers')
        if not 0 <= day <= 6:
            raise RescheduleError(f'{what}: day must be 0 (Mon) to 6 (Sun)')
        if not 1 <= week <= (plan.total_weeks or week):
            raise RescheduleError(f'{what}: week {week} is outside the plan (1-{plan.total_weeks})')
        if date_of(week, day) < today:
            raise RescheduleError(f'{what}: {label(week, day)} is in the past')

    existing = {w.id: w for w in db.query(TrainingWorkout).filter(
        TrainingWorkout.plan_id == plan.id).all()}

    def editable(workout_id, what):
        w = existing.get(workout_id)
        if not w:
            raise RescheduleError(f'{what}: workout {workout_id} is not on the active plan')
        if w.completed:
            raise RescheduleError(f'{what}: {label(w.week_number, w.day_of_week)} is already completed')
        if w.skipped:
            raise RescheduleError(f'{what}: {label(w.week_number, w.day_of_week)} is skipped — '
                                  'use add with copy_from to re-place it on another day')
        if date_of(w.week_number, w.day_of_week) < today:
            raise RescheduleError(f'{what}: {label(w.week_number, w.day_of_week)} is in the past')
        return w

    # Plan every change against in-memory slots before touching a row, so a
    # rejected batch leaves the plan exactly as it was.
    slots = {wid: (w.week_number, w.day_of_week) for wid, w in existing.items()}
    touched = set()
    ops = []
    for i, ch in enumerate(changes, 1):
        # Some providers hand back whole numbers as floats (5.0).
        ch = {k: int(v) if k in ('week', 'day') and isinstance(v, float) and v.is_integer() else v
              for k, v in ch.items()}
        action = ch.get('action')
        what = f'change {i} ({action})'
        if action in ('move', 'modify', 'delete'):
            wid = ch.get('workout_id')
            w = editable(wid, what)
            if wid in touched:
                raise RescheduleError(f'{what}: workout {wid} appears in more than one change')
            touched.add(wid)
            if action == 'move':
                check_slot(ch.get('week'), ch.get('day'), what)
                slots[wid] = (ch['week'], ch['day'])
            elif action == 'delete':
                del slots[wid]
            elif action == 'modify' and not any(k in ch for k in _EDITABLE + ('note',)):
                raise RescheduleError(f'{what}: nothing to change')
            if 'steps' in ch and ch['steps'] is not None and normalize_steps(ch['steps']) is None:
                raise RescheduleError(f'{what}: steps are not a valid step list')
            ops.append((action, ch, w))
        elif action == 'add':
            check_slot(ch.get('week'), ch.get('day'), what)
            source = None
            if ch.get('copy_from'):
                source = existing.get(ch['copy_from'])
                if not source:
                    raise RescheduleError(f"{what}: copy_from {ch['copy_from']} is not on the active plan")
            elif not all(ch.get(k) not in (None, '') for k in ('type', 'description')):
                raise RescheduleError(f'{what}: add needs type and description, or copy_from')
            if 'steps' in ch and ch['steps'] is not None and normalize_steps(ch['steps']) is None:
                raise RescheduleError(f'{what}: steps are not a valid step list')
            slots[f'new{i}'] = (ch['week'], ch['day'])
            ops.append((action, ch, source))
        else:
            raise RescheduleError(f"{what}: unknown action — use move, modify, delete or add")

    seen = {}
    for key, slot in slots.items():
        if slot in seen:
            raise RescheduleError(
                f'{label(*slot)} would hold two sessions — move or delete the one already '
                f'there in the same call')
        seen[slot] = key

    log = []
    summary = []
    for action, ch, w in ops:
        note = ch.get('note')
        if action == 'move':
            before = _snapshot(w)
            from_label = DAY_NAMES[w.day_of_week][:3]
            w.week_number, w.day_of_week = ch['week'], ch['day']
            w.adjustment_note = note or f'Moved from {from_label}'
            log.append({'workout_id': w.id, 'action': 'move', 'before': before, 'after': _snapshot(w)})
            summary.append(f"{before['type']} {label(before['week'], before['day'])} → {label(ch['week'], ch['day'])}")
        elif action == 'modify':
            before = _snapshot(w)
            if 'type' in ch:
                w.workout_type = ch['type']
            if 'description' in ch:
                w.description = ch['description']
            if 'distance_km' in ch:
                w.distance_km = ch['distance_km']
            if 'target_pace' in ch:
                w.target_pace = ch['target_pace']
            if 'steps' in ch:
                steps = normalize_steps(ch['steps']) if ch['steps'] else None
                w.structured_steps = {'steps': steps} if steps else None
            if note:
                w.adjustment_note = note
            log.append({'workout_id': w.id, 'action': 'modify', 'before': before, 'after': _snapshot(w)})
            summary.append(f"{label(w.week_number, w.day_of_week)} {before['type']} changed")
        elif action == 'delete':
            log.append({'workout_id': w.id, 'action': 'delete', 'before': _snapshot(w)})
            summary.append(f"{w.workout_type} {label(w.week_number, w.day_of_week)} removed")
            db.delete(w)
        elif action == 'add':
            source = w
            if source is not None:
                data = {'type': source.workout_type, 'description': source.description,
                        'distance_km': source.distance_km, 'target_pace': source.target_pace,
                        'steps': (source.structured_steps or {}).get('steps')}
                data.update({k: ch[k] for k in _EDITABLE if k in ch})
                default_note = f'Moved from {DAY_NAMES[source.day_of_week][:3]}'
            else:
                data = {k: ch.get(k) for k in _EDITABLE}
                default_note = None
            data.update(week=ch['week'], day=ch['day'])
            new = _build_workout(plan.id, data)
            new.adjustment_note = note or default_note
            db.add(new)
            db.flush()
            log.append({'workout_id': new.id, 'action': 'add', 'copy_from': ch.get('copy_from'),
                        'after': _snapshot(new)})
            summary.append(f"{new.workout_type} added {label(ch['week'], ch['day'])}")

    _log_adjustment(db, plan, user_id, 'reschedule', reason, '; '.join(summary), log)
    db.commit()
    return {'applied': len(log), 'summary': summary,
            'message': 'Plan updated. Remind the athlete to re-send any moved session to their watch.'}
