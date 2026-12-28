"""
Goal and Training Plan API endpoints
"""
from flask import jsonify, request
from datetime import datetime
from models import Goal, TrainingPlan, TrainingWorkout, PlanAdjustment
from database import SessionLocal
from active_goals import active_plan
from goal_edit import apply_changes


def get_goals(user):
    """Get all goals for user: the one the active plan is for, then the rest by date, earliest first"""
    db = SessionLocal()
    try:
        plan = active_plan(db, user.id)
        goals = db.query(Goal).filter(Goal.user_id == user.id).order_by(Goal.race_date).all()
        goals.sort(key=lambda goal: not (plan and plan.goal_id == goal.id))

        return jsonify({
            'goals': [{
                'id': goal.id,
                'name': goal.name,
                'race_distance': goal.race_distance,
                'race_date': goal.race_date.isoformat() if goal.race_date else None,
                'target_time_seconds': goal.target_time_seconds,
                'notes': goal.notes,
                'status': goal.status,
                # The name of the active training plan, on the goal it's for
                'active_plan': plan.name if plan and plan.goal_id == goal.id else None,
                'created_at': goal.created_at.isoformat() if goal.created_at else None
            } for goal in goals]
        })
    finally:
        db.close()


def create_goal(user):
    """Create a new goal"""
    db = SessionLocal()
    try:
        data = request.json

        # Parse race date
        race_date = datetime.fromisoformat(data['race_date'].replace('Z', '+00:00'))

        goal = Goal(
            user_id=user.id,
            name=data['name'],
            race_distance=data['race_distance'],
            race_date=race_date,
            target_time_seconds=data.get('target_time_seconds'),
            notes=data.get('notes', '')
        )

        db.add(goal)
        db.commit()
        db.refresh(goal)

        return jsonify({
            'success': True,
            'goal': {
                'id': goal.id,
                'name': goal.name,
                'race_distance': goal.race_distance,
                'race_date': goal.race_date.isoformat(),
                'target_time_seconds': goal.target_time_seconds,
                'notes': goal.notes,
                'status': goal.status
            }
        })
    except Exception as e:
        db.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        db.close()


def update_goal(user, goal_id):
    """Update a goal"""
    db = SessionLocal()
    try:
        goal = db.query(Goal).filter(Goal.id == goal_id, Goal.user_id == user.id).first()

        if not goal:
            return jsonify({'error': 'Goal not found'}), 404

        try:
            plan_notice = apply_changes(db, goal, request.json)
        except ValueError as e:
            return jsonify({'error': str(e)}), 400

        db.commit()
        db.refresh(goal)

        return jsonify({
            'success': True,
            'goal': {
                'id': goal.id,
                'name': goal.name,
                'race_distance': goal.race_distance,
                'race_date': goal.race_date.isoformat(),
                'target_time_seconds': goal.target_time_seconds,
                'notes': goal.notes,
                'status': goal.status
            },
            'plan_notice': plan_notice
        })
    except Exception as e:
        db.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        db.close()


def delete_goal(user, goal_id):
    """Delete a goal"""
    db = SessionLocal()
    try:
        goal = db.query(Goal).filter(Goal.id == goal_id, Goal.user_id == user.id).first()

        if not goal:
            return jsonify({'error': 'Goal not found'}), 404

        # Cascade: a goal's plans (of any status — active, replaced, or
        # cancelled) and those plans' workouts are only ever meaningful in
        # relation to the goal, so deleting the goal takes them with it
        # rather than leaving an orphaned, inaccessible plan blocking
        # re-deletion with no UI path to remove it directly.
        plan_ids = [p.id for p in db.query(TrainingPlan).filter(TrainingPlan.goal_id == goal_id).all()]
        if plan_ids:
            db.query(TrainingWorkout).filter(TrainingWorkout.plan_id.in_(plan_ids)).delete(synchronize_session=False)
            db.query(PlanAdjustment).filter(PlanAdjustment.plan_id.in_(plan_ids)).delete(synchronize_session=False)
            db.query(TrainingPlan).filter(TrainingPlan.id.in_(plan_ids)).delete(synchronize_session=False)

        db.delete(goal)
        db.commit()

        return jsonify({
            'success': True,
            'message': 'Goal deleted successfully',
            'deleted_plans': len(plan_ids)
        })
    except Exception as e:
        db.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        db.close()


def get_training_plans(user):
    """Get training plans for user"""
    db = SessionLocal()
    try:
        plans = db.query(TrainingPlan).filter(
            TrainingPlan.user_id == user.id
        ).order_by(TrainingPlan.created_at.desc()).all()

        result = []
        for plan in plans:
            # Get workout count
            workout_count = db.query(TrainingWorkout).filter(
                TrainingWorkout.plan_id == plan.id
            ).count()

            completed_count = db.query(TrainingWorkout).filter(
                TrainingWorkout.plan_id == plan.id,
                TrainingWorkout.completed == True
            ).count()

            result.append({
                'id': plan.id,
                'goal_id': plan.goal_id,
                'name': plan.name,
                'description': plan.description,
                'race_date': plan.race_date.isoformat() if plan.race_date else None,
                'start_date': plan.start_date.isoformat() if plan.start_date else None,
                'end_date': plan.end_date.isoformat() if plan.end_date else None,
                'total_weeks': plan.total_weeks,
                'phase_type': plan.phase_type,
                'rationale': plan.rationale,
                'status': plan.status,
                'workout_count': workout_count,
                'completed_count': completed_count,
                'created_at': plan.created_at.isoformat() if plan.created_at else None
            })

        return jsonify({'plans': result})
    finally:
        db.close()


def get_training_plan(user, plan_id):
    """Get training plan with workouts"""
    db = SessionLocal()
    try:
        plan = db.query(TrainingPlan).filter(
            TrainingPlan.id == plan_id,
            TrainingPlan.user_id == user.id
        ).first()

        if not plan:
            return jsonify({'error': 'Plan not found'}), 404

        # Get all workouts
        workouts = db.query(TrainingWorkout).filter(
            TrainingWorkout.plan_id == plan.id
        ).order_by(TrainingWorkout.week_number, TrainingWorkout.day_of_week).all()

        from route_shape import routes_for_user
        routes = routes_for_user(user.email, [w.actual_activity_id for w in workouts if w.completed])
        from datetime import date
        from run_volume import prev_four_week_run_km_for_user, week_run_km_for_user

        return jsonify({
            'week_run_km': week_run_km_for_user(user.email, date.today()),
            # The dashboard's week bar compares this week's planned km with it
            'prev_4wk_run_km': prev_four_week_run_km_for_user(user.email, date.today()),
            'plan': {
                'id': plan.id,
                'goal_id': plan.goal_id,
                'name': plan.name,
                'description': plan.description,
                'race_date': plan.race_date.isoformat() if plan.race_date else None,
                'start_date': plan.start_date.isoformat() if plan.start_date else None,
                'end_date': plan.end_date.isoformat() if plan.end_date else None,
                'total_weeks': plan.total_weeks,
                'phase_type': plan.phase_type,
                'rationale': plan.rationale,
                'status': plan.status
            },
            'workouts': [{
                'id': w.id,
                'week_number': w.week_number,
                'day_of_week': w.day_of_week,
                'workout_type': w.workout_type,
                'description': w.description,
                'distance_km': w.distance_km,
                'target_pace': w.target_pace,
                'intervals': w.intervals,
                'notes': w.notes,
                'completed': w.completed,
                'completed_at': w.completed_at.isoformat() if w.completed_at else None,
                'actual_activity_id': w.actual_activity_id,
                'route': routes.get(str(w.actual_activity_id)) if w.completed else None,
                'workout_feedback': w.workout_feedback,
                'actual_distance_km': w.actual_distance_km,
                'actual_avg_pace': w.actual_avg_pace,
                'actual_avg_hr': w.actual_avg_hr,
                'actual_duration': w.actual_duration,
                'skipped': bool(w.skipped),
                'skipped_reason': w.skipped_reason,
                'adjustment_note': w.adjustment_note
            } for w in workouts]
        })
    finally:
        db.close()
