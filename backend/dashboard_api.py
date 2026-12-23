"""
Dashboard API endpoints
"""
from flask import jsonify
from models import UserSettings
from garmin_router import GarminRouter


def get_dashboard_data(user, db):
    """Get all dashboard data for a user"""

    # Get user settings
    settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

    if not settings:
        return jsonify({'error': 'User not configured'}), 404

    # Check if data exists
    from paths import garmin_db_for
    garmin_db = garmin_db_for(user.email)
    if not garmin_db.exists():
        return jsonify({'error': 'No Garmin data synced yet'}), 404

    # Initialize router
    router = GarminRouter(user, settings)

    try:
        # Get all dashboard data
        prs = router.get_personal_records()
        weekly = router.get_weekly_summary()
        health = router.get_todays_health()
        activities = router.get_recent_activities(limit=5)
        # The Activities view's Recent tab shows these, route icons included
        from route_shape import routes_for_user
        routes = routes_for_user(user.email, [a['id'] for a in activities])
        for a in activities:
            a['route'] = routes.get(str(a['id']))
        from shoes import add_shoes
        add_shoes(db, user.id, activities)
        training = router.get_training_status()
        predictions = router.get_race_predictions()

        from models import primary_sport_for
        primary_sport = primary_sport_for(db, user.id)
        rowing_week = router.get_weekly_rowing_summary()

        # Format PRs for display with date/year information
        formatted_prs = {}
        for distance, data in prs.items():
            pr_date = data.get('date', '')
            pr_year = pr_date[:4] if pr_date else None
            formatted_prs[distance] = {
                'time': data['formatted'],
                'date': pr_date,
                'year': pr_year,
                'activity_id': data.get('activity_id')
            }

        return jsonify({
            'personal_records': formatted_prs,
            'race_predictions': predictions,
            'weekly_summary': weekly,
            'todays_health': health,
            'recent_activities': activities,
            'training_status': training,
            'primary_sport': primary_sport,
            'rowing_summary': rowing_week,
            # A rower's running PRs only earn dashboard space while they still run
            'recent_running': router.has_recent_running(days=28),
            'user': {
                'name': user.name,
                'email': user.email
            }
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500
